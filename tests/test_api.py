"""Offline API tests: no real YouTube or Gemini calls."""
import os
from pathlib import Path
import pytest
from fastapi.testclient import TestClient

os.environ['TUBEINSIGHT_DB_PATH'] = str(Path(__file__).parent / 'test_tubeinsight.db')

import database
import main
from ai_service import GeneratedContent
from language_validator import validate_generated_language, detect_script


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(database, 'DB_PATH', tmp_path / 'test.db')
    with TestClient(main.app) as client:
        yield client


def test_folders_and_duplicate(client):
    assert client.get('/health').json()['status'] == 'ok'
    response = client.post('/folders', json={'name': 'Cars'})
    assert response.status_code == 201
    assert client.post('/folders', json={'name': 'Cars'}).status_code == 409
    assert client.get('/folders').json() == [{'id': 1, 'name': 'Cars'}]
    assert client.post('/folders', json={'name': '    '}).status_code == 422


def test_files_and_safe_folder_deletion(client):
    folder = client.post('/folders', json={'name': 'Cars'}).json()['id']
    created = client.post('/files', json={'title': 'Car Review', 'folder_id': folder,
                                         'content': {'summary': 'Good for a family'}})
    assert created.status_code == 201
    file_id = created.json()['id']
    assert client.get(f'/files/{file_id}').json()['content']['summary'] == 'Good for a family'
    assert client.delete(f'/folders/{folder}').status_code == 409
    assert client.patch(f'/files/{file_id}', json={'title': 'SUV Review'}).status_code == 200
    assert len(client.get('/files?q=SUV').json()) == 1
    assert client.get(f'/folders/{folder}/files').json()[0]['title'] == 'SUV Review'
    assert client.delete(f'/files/{file_id}').status_code == 204
    assert client.get(f'/files/{file_id}').status_code == 404
    assert client.delete(f'/folders/{folder}').status_code == 204


def test_share_and_revoke(client):
    folder = client.post('/folders', json={'name': 'Travel'}).json()['id']
    file_id = client.post('/files', json={'title': '<script>alert(1)</script>',
                               'folder_id': folder, 'content': {'note': '<b>hello</b>'}}).json()['id']
    share = client.post(f'/files/{file_id}/share').json()
    html = client.get(share['path'])
    assert html.status_code == 200
    assert '<script>alert(1)</script>' not in html.text
    assert '&lt;script&gt;' in html.text
    assert client.delete(f'/files/{file_id}/share').status_code == 204
    assert client.get(share['path']).status_code == 404


def test_analyze_with_mocked_providers(client, monkeypatch):
    folder = client.post('/folders', json={'name': 'Cars'}).json()['id']
    monkeypatch.setenv('GEMINI_API_KEY', 'TEST_KEY_DO_NOT_USE')
    monkeypatch.setattr(main, 'get_video_transcript', lambda id: 'A car review transcript')
    def fake_gen(*args):
        return GeneratedContent(title='An SUV review', category='Automotive',
          content_type='summary', summary='A car review.', key_points=['Features discussed'])
    monkeypatch.setattr(main, 'generate_content', fake_gen)
    payload = {'url': 'https://youtu.be/t5OYBRtw1JM', 'folder_id': folder,
        'output_language': 'English', 'file_name': 'My car notes', 'content_type': 'auto'}
    resp = client.post('/analyze', json=payload)
    assert resp.status_code == 201, resp.text
    assert resp.json()['file_name'] == 'My car notes'
    assert client.get(f'/files/{resp.json()["file_id"]}').json()['title'] == 'My car notes'
    assert client.post('/analyze', json={**payload,'url':'https://example.com/?v=t5OYBRtw1JM'}).status_code == 400


def test_duplicate_detection_and_three_options(client, monkeypatch):
    folder = client.post('/folders', json={'name': 'Recipes'}).json()['id']
    monkeypatch.setenv('GEMINI_API_KEY', 'TEST_KEY_DO_NOT_USE')
    monkeypatch.setattr(main, 'get_video_transcript', lambda id: 'Cooking video transcript')

    generation_count = 0
    def fake_gen(*args):
        nonlocal generation_count
        generation_count += 1
        return GeneratedContent(
            title=f'Chicken Biryani v{generation_count}',
            category='Main Course',
            content_type='recipe',
            summary=f'Biryani recipe version {generation_count}',
            ingredients=['Rice', f'Chicken {generation_count}kg', 'Spices'],
            steps=['Wash rice', f'Cook chicken step {generation_count}'],
            tips=['Serve hot']
        )
    monkeypatch.setattr(main, 'generate_content', fake_gen)

    payload = {
        'url': 'https://youtu.be/t5OYBRtw1JM',
        'folder_id': folder,
        'output_language': 'English',
        'file_name': 'Chicken Biryani',
        'content_type': 'recipe'
    }

    # 1. First save: should create successfully (status 201)
    resp1 = client.post('/analyze', json=payload)
    assert resp1.status_code == 201
    file_id_1 = resp1.json()['file_id']
    assert resp1.json()['file_name'] == 'Chicken Biryani'

    # 2. Second save with no changes: should detect duplicate (status 200, status == 'duplicate_found')
    resp2 = client.post('/analyze', json=payload)
    assert resp2.status_code == 200
    data2 = resp2.json()
    assert data2['status'] == 'duplicate_found'
    assert data2['existing_file']['id'] == file_id_1
    assert data2['existing_file']['content']['ingredients'] == ['Rice', 'Chicken 1kg', 'Spices']
    assert data2['new_file']['content']['ingredients'] == ['Rice', 'Chicken 2kg', 'Spices']

    # 3. Test Option: 'leave' (leaves existing file untouched)
    resp_leave = client.post('/analyze', json={**payload, 'duplicate_action': 'leave'})
    assert resp_leave.status_code == 200
    assert resp_leave.json()['status'] == 'left_as_is'
    # Existing content is still v1
    file_check = client.get(f'/files/{file_id_1}').json()
    assert file_check['content']['ingredients'] == ['Rice', 'Chicken 1kg', 'Spices']

    # 4. Test Option: 'replace' (replaces existing file with new version)
    resp_replace = client.post('/analyze', json={**payload, 'duplicate_action': 'replace', 'replace_file_id': file_id_1})
    assert resp_replace.status_code == 200
    assert resp_replace.json()['status'] == 'replaced'
    file_check_after_replace = client.get(f'/files/{file_id_1}').json()
    assert file_check_after_replace['content']['ingredients'] == ['Rice', 'Chicken 4kg', 'Spices']

    # 5. Test Option: 'keep_both' (saves as a new file)
    resp_keep = client.post('/analyze', json={**payload, 'duplicate_action': 'keep_both'})
    assert resp_keep.status_code == 201
    file_id_2 = resp_keep.json()['file_id']
    assert file_id_2 != file_id_1
    # Both files exist in folder
    folder_files = client.get(f'/folders/{folder}/files').json()
    assert len(folder_files) == 2


def test_folder_rename_and_force_delete(client):
    folder = client.post('/folders', json={'name': 'Old Name'}).json()['id']

    # Test Rename
    renamed = client.patch(f'/folders/{folder}', json={'name': 'New Name'})
    assert renamed.status_code == 200
    assert renamed.json()['name'] == 'New Name'

    # Add a file into this folder
    client.post('/files', json={'title': 'Note 1', 'folder_id': folder, 'content': {'summary': 'A note'}})

    # Deleting without force should fail with 409
    assert client.delete(f'/folders/{folder}').status_code == 409

    # Deleting with force=True should succeed with 204 and remove folder and files
    assert client.delete(f'/folders/{folder}?force=true').status_code == 204
    assert client.get(f'/folders/{folder}/files').status_code == 404


def test_regional_languages_script_validator():
    # Telugu
    telugu_content = GeneratedContent(
        title='చికెన్ బిర్యానీ',
        category='వంటకాలు',
        content_type='recipe',
        summary='రుచికరమైన బిర్యానీ తయారీ విధానం',
        steps=['మొదట చికెన్ శుభ్రం చేయండి', 'అన్నం ఉడికించండి']
    )
    assert validate_generated_language(telugu_content, 'Telugu')['valid'] is True

    # Hindi
    hindi_content = GeneratedContent(
        title='चिकन बिरयानी',
        category='व्यंजन',
        content_type='recipe',
        summary='स्वादिष्ट बिरयानी बनाने की विधि',
        steps=['पहले चिकन धोएं', 'चावल पकाएं']
    )
    assert validate_generated_language(hindi_content, 'Hindi')['valid'] is True

    # Tamil
    tamil_content = GeneratedContent(
        title='சிக்கன் பிரியாணி',
        category='சமையல்',
        content_type='recipe',
        summary='சுவையான பிரியாணி செய்முறை',
        steps=['முதலில் கோழியை கழுவவும்']
    )
    assert validate_generated_language(tamil_content, 'Tamil')['valid'] is True

    # Kannada
    kannada_content = GeneratedContent(
        title='ಚಿಕನ್ ಬಿರಿಯಾನಿ',
        category='ಅಡುಗೆ',
        content_type='recipe',
        summary='ರುಚಿಕರವಾದ ಬಿರಿಯಾನಿ ವಿಧಾನ',
        steps=['ಮೊದಲು ಚಿಕನ್ ತೊಳೆಯಿರಿ']
    )
    assert validate_generated_language(kannada_content, 'Kannada')['valid'] is True

    # Mismatch check: Telugu title when Hindi expected
    mismatch_content = GeneratedContent(
        title='చికెన్ బిర్యానీ',
        category='व्यंजन',
        content_type='recipe',
        summary='स्वादिष्ट बिरयानी बनाने की विधि',
        steps=['चावल पकाएं']
    )
    check = validate_generated_language(mismatch_content, 'Hindi')
    assert check['valid'] is False
    assert check['field'] == 'title'
    assert check['expected'] == 'Hindi'
    assert check['detected'] == 'Telugu'


def test_move_file_between_folders(client):
    f1 = client.post('/folders', json={'name': 'Recipes'}).json()['id']
    f2 = client.post('/folders', json={'name': 'Favorites'}).json()['id']
    file_id = client.post('/files', json={'title': 'Chicken Curry', 'folder_id': f1, 'content': {'steps': ['Cook']}}).json()['id']

    assert len(client.get(f'/folders/{f1}/files').json()) == 1
    assert len(client.get(f'/folders/{f2}/files').json()) == 0

    # Move to Favorites folder
    move_resp = client.patch(f'/files/{file_id}', json={'folder_id': f2})
    assert move_resp.status_code == 200
    assert move_resp.json()['folder_id'] == f2

    # Verify f1 has 0 files and f2 has the file
    assert len(client.get(f'/folders/{f1}/files').json()) == 0
    f2_files = client.get(f'/folders/{f2}/files').json()
    assert len(f2_files) == 1
    assert f2_files[0]['id'] == file_id
    assert f2_files[0]['title'] == 'Chicken Curry'


def test_translate_file_in_place_and_as_copy(client, monkeypatch):
    folder = client.post('/folders', json={'name': 'Cooking'}).json()['id']
    file_id = client.post('/files', json={
        'title': 'Chicken Curry',
        'folder_id': folder,
        'content_type': 'recipe',
        'output_language': 'English',
        'content': {'summary': 'A simple curry', 'ingredients': ['Chicken', 'Curry powder'], 'steps': ['Cook chicken']}
    }).json()['id']

    # 1. Test missing GEMINI_API_KEY returns 503
    import main
    monkeypatch.setattr(main, 'ENV_PATH', Path('/non/existent/.env'))
    monkeypatch.delenv('GEMINI_API_KEY', raising=False)
    resp_nokey = client.post(f'/files/{file_id}/translate', json={'target_language': 'Telugu'})
    assert resp_nokey.status_code == 503

    # 2. Mock translate_content
    monkeypatch.setenv('GEMINI_API_KEY', 'TEST_KEY')
    def fake_translate(content, target_language, content_type='auto'):
        if target_language == 'Telugu':
            return GeneratedContent(
                title='చికెన్ కూర',
                category='వంటకాలు',
                content_type='recipe',
                summary='సాధారణ చికెన్ కూర',
                ingredients=['చికెన్', 'మసాలా'],
                steps=['చికెన్ ఉడికించండి']
            )
        elif target_language == 'Hindi':
            return GeneratedContent(
                title='चिकन करी',
                category='व्यंजन',
                content_type='recipe',
                summary='सरल चिकन करी',
                ingredients=['चिकन', 'मसाला'],
                steps=['चिकन पकाएं']
            )
        return GeneratedContent(title='Test', category='Test', content_type='recipe', summary='Test')

    monkeypatch.setattr(main, 'translate_content', fake_translate)

    # 3. Test changing language in place (save_as_copy=False)
    resp_update = client.post(f'/files/{file_id}/translate', json={
        'target_language': 'Telugu',
        'save_as_copy': False
    })
    assert resp_update.status_code == 200
    assert resp_update.json()['output_language'] == 'Telugu'
    assert resp_update.json()['title'] == 'చికెన్ కూర'
    assert resp_update.json()['saved_as_copy'] is False

    # Check database row
    f_telugu = client.get(f'/files/{file_id}').json()
    assert f_telugu['output_language'] == 'Telugu'
    assert f_telugu['title'] == 'చికెన్ కూర'
    assert f_telugu['content']['summary'] == 'సాధారణ చికెన్ కూర'

    # 4. Test changing language and saving as a new copy (save_as_copy=True)
    resp_copy = client.post(f'/files/{file_id}/translate', json={
        'target_language': 'Hindi',
        'save_as_copy': True
    })
    assert resp_copy.status_code == 200
    copy_file_id = resp_copy.json()['file_id']
    assert copy_file_id != file_id
    assert resp_copy.json()['saved_as_copy'] is True
    assert resp_copy.json()['output_language'] == 'Hindi'

    # Check that both files exist in the folder
    folder_files = client.get(f'/folders/{folder}/files').json()
    assert len(folder_files) == 2
    # Original remains Telugu
    assert client.get(f'/files/{file_id}').json()['output_language'] == 'Telugu'
    # Copy is Hindi
    assert client.get(f'/files/{copy_file_id}').json()['output_language'] == 'Hindi'


def test_gemini_503_fallback_behavior(monkeypatch):
    import ai_service
    from unittest.mock import MagicMock

    models_attempted = []
    def fake_generate_content(model, contents, config):
        models_attempted.append(model)
        if model == 'gemini-3.5-flash':
            raise Exception("503 UNAVAILABLE. {'error': {'code': 503, 'message': 'This model is currently experiencing high demand.'}}")
        mock_resp = MagicMock()
        mock_resp.text = '{"title":"Pulao","category":"Main","content_type":"recipe","summary":"Rice dish","ingredients":[],"steps":[],"tips":[]}'
        return mock_resp

    fake_client = MagicMock()
    fake_client.models.generate_content = fake_generate_content
    monkeypatch.setattr(ai_service.time, 'sleep', lambda s: None)

    result_text = ai_service._generate_with_retry_and_fallback(fake_client, "Test transcript", "Instruction")
    assert "Pulao" in result_text
    assert 'gemini-3.5-flash' in models_attempted
    assert 'gemini-3.5-flash-lite' in models_attempted or 'gemini-3.8-flash' in models_attempted


def test_custom_transcript_fallback_when_unavailable(client, monkeypatch):
    folder = client.post('/folders', json={'name': 'Recipes'}).json()['id']
    monkeypatch.setattr(main, 'ENV_PATH', Path('/non/existent/.env'))
    monkeypatch.setattr(main, 'get_bodhan_stt_key', lambda *args, **kwargs: None)
    monkeypatch.delenv('BODHAN_API_KEY', raising=False)
    monkeypatch.delenv('BODHAN_STT_API_KEY', raising=False)
    monkeypatch.setenv('GEMINI_API_KEY', 'TEST_KEY')

    # Simulate YouTube transcripts being completely disabled
    def fail_transcript(video_id, *args, **kwargs):
        from youtube_transcript_api import TranscriptsDisabled
        raise TranscriptsDisabled(video_id)
    monkeypatch.setattr(main, 'get_video_transcript', fail_transcript)
    monkeypatch.setattr('test_transcript.get_video_description_fallback', lambda vid: None)

    # When no custom transcript is provided, should return 422 with helpful message
    payload_no_text = {
        'url': 'https://youtu.be/t5OYBRtw1JM',
        'folder_id': folder,
        'output_language': 'English',
        'content_type': 'recipe'
    }
    resp_fail = client.post('/analyze', json=payload_no_text)
    assert resp_fail.status_code == 422
    assert 'Transcript unavailable' in resp_fail.json()['detail']

    # When custom transcript/notes text is provided, should succeed without calling get_video_transcript
    def fake_gen(text, lang, c_type):
        return GeneratedContent(
            title='Pulao from Notes',
            category='Main Course',
            content_type='recipe',
            summary='Pulao made from manual notes',
            ingredients=['Rice', 'Spices'],
            steps=['Cook rice']
        )
    monkeypatch.setattr(main, 'generate_content', fake_gen)

    payload_with_text = {
        **payload_no_text,
        'transcript_text': 'Ingredients: 2 cups basmati rice, 1 kg chicken. Steps: Wash rice and cook chicken with spices.'
    }
    resp_success = client.post('/analyze', json=payload_with_text)
    assert resp_success.status_code == 201
    assert resp_success.json()['file_name'] == 'Pulao from Notes'


def test_bodhan_ai_speech_to_text_integration(client, monkeypatch):
    import bodhan_service

    # 1. Test key resolution returns None when not set
    monkeypatch.setattr(bodhan_service, 'ENV_PATH', Path('/non/existent/.env'))
    monkeypatch.delenv('BODHAN_API_KEY', raising=False)
    monkeypatch.delenv('BODHAN_STT_API_KEY', raising=False)
    assert bodhan_service.get_bodhan_stt_key() is None

    # 2. Mock transcribe_youtube_with_bodhan
    called_with = []
    def fake_bodhan_transcribe(url, language, api_key=None):
        called_with.append((url, language, api_key))
        return 'ఈరోజు ఫారం చికెన్ పులావ్ ఎలా చేయాలో చూద్దాం. ముందుగా చికెన్ శుభ్రం చేయండి.'
    monkeypatch.setattr(main, 'transcribe_youtube_with_bodhan', fake_bodhan_transcribe)

    # 3. Test direct /transcribe/bodhan endpoint
    resp_direct = client.post('/transcribe/bodhan', json={
        'url': 'https://youtu.be/t5OYBRtw1JM',
        'language': 'Telugu',
        'bodhan_api_key': 'test_bodhan_key'
    })
    assert resp_direct.status_code == 200
    assert 'ఈరోజు ఫారం చికెన్' in resp_direct.json()['transcript']
    assert called_with[-1] == ('https://youtu.be/t5OYBRtw1JM', 'Telugu', 'test_bodhan_key')

    # 4. Test /analyze using Bodhan when YouTube captions are disabled
    folder = client.post('/folders', json={'name': 'Bodhan Recipes'}).json()['id']
    monkeypatch.setenv('GEMINI_API_KEY', 'TEST_KEY')

    def fail_yt_transcript(video_id, preferred_languages=None, fallback_to_description=False):
        from youtube_transcript_api import TranscriptsDisabled
        raise TranscriptsDisabled(video_id)
    monkeypatch.setattr(main, 'get_video_transcript', fail_yt_transcript)

    def fake_gen(text, lang, c_type):
        return GeneratedContent(
            title='చికెన్ పులావ్',
            category='వంటకాలు',
            content_type='recipe',
            summary='రుచికరమైన పులావ్',
            ingredients=['చికెన్', 'బియ్యం'],
            steps=['చికెన్ ఉడికించండి']
        )
    monkeypatch.setattr(main, 'generate_content', fake_gen)

    resp_analyze = client.post('/analyze', json={
        'url': 'https://youtu.be/t5OYBRtw1JM',
        'folder_id': folder,
        'output_language': 'Telugu',
        'use_bodhan': True,
        'bodhan_api_key': 'test_bodhan_key'
    })
    assert resp_analyze.status_code == 201
    assert resp_analyze.json()['file_name'] == 'చికెన్ పులావ్'
    assert resp_analyze.json()['output_language'] == 'Telugu'
    assert resp_analyze.json()['transcription_source'] == 'bodhan_ai'


def test_bodhan_ocr_endpoints(client, monkeypatch):
    import base64
    fake_b64 = base64.b64encode(b'fake_image_bytes').decode('utf-8')

    def fake_ocr(image_bytes, mime_type='image/png', api_key=None, prompt=None):
        return "Paneer Butter Masala Recipe\nIngredients: Paneer 200g, Butter 2 tbsp"
    monkeypatch.setattr(main, 'extract_text_from_image', fake_ocr)
    monkeypatch.setattr(main, 'get_bodhan_ocr_key', lambda key=None: 'test_ocr_key')

    # Test /ocr endpoint
    resp_ocr = client.post('/ocr', json={
        'image_base64': fake_b64,
        'mime_type': 'image/png'
    })
    assert resp_ocr.status_code == 200
    assert 'Paneer Butter Masala' in resp_ocr.json()['extracted_text']

    # Test /analyze/ocr endpoint
    folder = client.post('/folders', json={'name': 'OCR Notes'}).json()['id']
    monkeypatch.setenv('GEMINI_API_KEY', 'TEST_KEY')

    def fake_gen(text, lang, c_type):
        return GeneratedContent(
            title='Paneer Butter Masala',
            category='Cooking',
            content_type='recipe',
            summary='Creamy paneer butter masala',
            ingredients=['Paneer 200g', 'Butter 2 tbsp'],
            steps=['Sauté spices', 'Add paneer cubes and simmer']
        )
    monkeypatch.setattr(main, 'generate_content', fake_gen)

    resp_analyze = client.post('/analyze/ocr', json={
        'image_base64': fake_b64,
        'folder_id': folder,
        'output_language': 'English',
        'content_type': 'recipe'
    })
    assert resp_analyze.status_code == 201
    assert resp_analyze.json()['status'] == 'created'
    assert resp_analyze.json()['file_name'] == 'Paneer Butter Masala'
    assert resp_analyze.json()['transcription_source'] == 'bodhan_ocr'


def test_coding_tutorial_with_code_snippets(client, monkeypatch):
    folder = client.post('/folders', json={'name': 'Python Tutorials'}).json()['id']
    monkeypatch.setenv('GEMINI_API_KEY', 'TEST_KEY')

    def fake_transcript(video_id, preferred_languages=None, fallback_to_description=False):
        return "Let's start with Hello World in Python. print('Hello, World!') displays text on the screen."
    monkeypatch.setattr(main, 'get_video_transcript', fake_transcript)

    def fake_gen(text, lang, c_type):
        return GeneratedContent(
            title='Python Hello World Program',
            category='Programming',
            content_type='tutorial',
            summary='Introduction to Python print function',
            key_points=['print is a built-in function'],
            sections=['Hello World Tutorial'],
            steps=['Write print("Hello, World!")', 'Run the code'],
            tips=['Use single or double quotes for strings'],
            code_snippets=['print("Hello, World!")']
        )
    monkeypatch.setattr(main, 'generate_content', fake_gen)

    resp = client.post('/analyze', json={
        'url': 'https://www.youtube.com/shorts/nluUYtejoIE',
        'folder_id': folder,
        'output_language': 'English',
        'content_type': 'tutorial'
    })
    assert resp.status_code == 201
    file_id = resp.json()['file_id']
    content = resp.json()['content']
    assert 'code_snippets' in content
    assert content['code_snippets'] == ['print("Hello, World!")']

    # Verify retrieval
    get_file = client.get(f'/files/{file_id}')
    assert get_file.status_code == 200
    assert get_file.json()['content']['code_snippets'] == ['print("Hello, World!")']


def test_video_frame_ocr_flow(client, monkeypatch):
    folder = client.post('/folders', json={'name': 'Video OCR'}).json()['id']
    monkeypatch.setenv('GEMINI_API_KEY', 'TEST_KEY')

    # Mock extract_text_from_video_frames
    def fake_video_ocr(url, max_frames=5, api_key=None):
        return "# Hello World in Python\nprint('Hello, world!')"
    monkeypatch.setattr(main, 'extract_text_from_video_frames', fake_video_ocr)

    # 1. Test direct /ocr/video endpoint
    resp_video_ocr = client.post('/ocr/video', json={
        'url': 'https://www.youtube.com/shorts/nluUYtejoIE',
        'max_frames': 3
    })
    assert resp_video_ocr.status_code == 200
    assert "print('Hello, world!')" in resp_video_ocr.json()['extracted_text']

    # 2. Test /analyze with use_video_ocr: True combines captions + video OCR
    def fake_transcript(video_id, preferred_languages=None, fallback_to_description=False):
        return "Spoken: Let's write our first program."
    monkeypatch.setattr(main, 'get_video_transcript', fake_transcript)

    passed_input = []
    def fake_gen(text, lang, c_type):
        passed_input.append(text)
        return GeneratedContent(
            title='Python First Program',
            category='Coding',
            content_type='tutorial',
            summary='Tutorial with on-screen code',
            code_snippets=["print('Hello, world!')"]
        )
    monkeypatch.setattr(main, 'generate_content', fake_gen)

    resp_analyze = client.post('/analyze', json={
        'url': 'https://www.youtube.com/shorts/nluUYtejoIE',
        'folder_id': folder,
        'output_language': 'English',
        'use_video_ocr': True
    })
    assert resp_analyze.status_code == 201
    assert resp_analyze.json()['transcription_source'] == 'youtube_captions_plus_ocr'
    assert 'SPOKEN AUDIO TRANSCRIPT' in passed_input[-1]
    assert 'ON-SCREEN VISUAL TEXT & CODE' in passed_input[-1]


def test_study_notes_detailed_and_reference(client, monkeypatch):
    folder = client.post('/folders', json={'name': 'Study Folder'}).json()['id']
    monkeypatch.setenv('GEMINI_API_KEY', 'TEST_KEY')

    def fake_transcript(video_id, preferred_languages=None, fallback_to_description=False):
        return "In this lesson, we study Python programming basics and syntax."
    monkeypatch.setattr(main, 'get_video_transcript', fake_transcript)

    def fake_gen(text, lang, c_type):
        return GeneratedContent(
            title='Python In-Depth Study Notes',
            category='Education',
            content_type='study_notes',
            summary='Comprehensive study guide covering Python fundamentals and execution model.',
            key_points=[
                'Python is an interpreted, dynamically typed language.',
                'The print function outputs formatted text to stdout.',
                'Strings can be delineated by single, double, or triple quotes.',
                'Indentation enforces code readability and block structure.',
                'Variables do not require explicit type declaration.'
            ],
            detailed_notes=[
                'Execution Model: Python code is compiled into bytecode before being interpreted by the PVM.',
                'Built-in Functions: print() takes variable arguments (*objects, sep=" ", end="\\n").'
            ],
            more_reference='For more reference, go through this: Refer to the official Python 3 documentation on built-in functions (https://docs.python.org/3/library/functions.html#print). Review PEP 8 styling conventions.',
            code_snippets=['print("Hello, World!")']
        )
    monkeypatch.setattr(main, 'generate_content', fake_gen)

    resp = client.post('/analyze', json={
        'url': 'https://www.youtube.com/shorts/nluUYtejoIE',
        'folder_id': folder,
        'output_language': 'English',
        'content_type': 'study_notes'
    })
    assert resp.status_code == 201
    file_id = resp.json()['file_id']
    content = resp.json()['content']
    assert content['summary'].startswith('Comprehensive study guide')
    assert len(content['key_points']) >= 5
    assert len(content['detailed_notes']) >= 2
    assert 'For more reference, go through this:' in content['more_reference']

    # Verify retrieval from db
    saved = client.get(f'/files/{file_id}').json()
    assert saved['content']['detailed_notes'] == content['detailed_notes']
    assert saved['content']['more_reference'] == content['more_reference']


def test_practice_quiz_generation_and_errors(client, monkeypatch):
    from ai_service import Quiz, QuizQuestion

    # 1. 404 for non-existent file
    assert client.post('/files/99999/quiz').status_code == 404

    # Create folder
    folder = client.post('/folders', json={'name': 'Quiz Folder'}).json()['id']

    # Non-study_notes file (e.g. recipe) must be rejected with 400 Bad Request
    recipe_file = client.post('/files', json={
        'title': 'Pizza Recipe',
        'folder_id': folder,
        'content_type': 'recipe',
        'content': {
            'title': 'Pizza Recipe',
            'content_type': 'recipe',
            'summary': 'How to bake delicious pizza',
            'ingredients': ['Flour', 'Yeast', 'Cheese']
        }
    }).json()['id']

    recipe_quiz_resp = client.post(f'/files/{recipe_file}/quiz')
    assert recipe_quiz_resp.status_code == 400
    assert 'only available for Study Notes' in recipe_quiz_resp.json()['detail']

    # Create a study_notes file
    created = client.post('/files', json={
        'title': 'Python Basics',
        'folder_id': folder,
        'content_type': 'study_notes',
        'content': {
            'title': 'Python Basics',
            'content_type': 'study_notes',
            'summary': 'Intro to Python',
            'key_points': ['print displays text'],
            'detailed_notes': ['print writes to console'],
            'more_reference': 'For more reference, go through this: python.org'
        }
    })
    file_id = created.json()['id']

    # 2. Mock generate_quiz success
    def fake_generate_quiz(content, language='English'):
        return Quiz(
            title='Python Basics Quiz',
            topic='Python Programming',
            questions=[
                QuizQuestion(
                    question='What is the primary function used to print output to the screen in Python?',
                    options=['print()', 'echo()', 'System.out.println()', 'console.log()'],
                    correct_answer='print()',
                    explanation='In Python, the built-in function print() outputs text to stdout.'
                ),
                QuizQuestion(
                    question='How are strings defined in Python?',
                    options=['Inside quotes', 'Inside parentheses only', 'Inside curly braces', 'With dollar signs'],
                    correct_answer='Inside quotes',
                    explanation='Strings in Python can be enclosed in single, double, or triple quotes.'
                )
            ]
        )
    monkeypatch.setattr(main, 'generate_quiz', fake_generate_quiz)

    quiz_resp = client.post(f'/files/{file_id}/quiz')
    assert quiz_resp.status_code == 200
    data = quiz_resp.json()
    assert data['status'] == 'ok'
    assert data['file_id'] == file_id
    quiz = data['quiz']
    assert quiz['title'] == 'Python Basics Quiz'
    assert len(quiz['questions']) == 2
    assert quiz['questions'][0]['correct_answer'] == 'print()'

    # 3. Test 503 high-demand handling
    def failing_quiz_503(content, language='English'):
        raise RuntimeError('503 Service Unavailable: high demand')
    monkeypatch.setattr(main, 'generate_quiz', failing_quiz_503)

    resp_503 = client.post(f'/files/{file_id}/quiz')
    assert resp_503.status_code == 503
    assert 'high demand' in resp_503.json()['detail']


def test_postgres_database_adapter(monkeypatch):
    import database
    from database import (
        get_database_url,
        Row,
        PostgresConnectionWrapper,
        DatabaseIntegrityError,
    )

    # 1. URL translation test (Render uses postgres://)
    monkeypatch.setenv('DATABASE_URL', 'postgres://user:pass@ep-host.oregon-postgres.render.com/db')
    assert get_database_url() == 'postgresql://user:pass@ep-host.oregon-postgres.render.com/db'

    monkeypatch.delenv('DATABASE_URL', raising=False)
    assert get_database_url() is None

    # 2. Dual-access Row wrapper test
    r = Row({'id': 42, 'name': 'Electronics'}, [42, 'Electronics'])
    assert r['id'] == 42
    assert r['name'] == 'Electronics'
    assert r[0] == 42
    assert r[1] == 'Electronics'
    assert dict(r) == {'id': 42, 'name': 'Electronics'}

    # 3. Query transformation and lastrowid simulation
    executed_queries = []

    class FakeCursor:
        def __init__(self, data=None):
            self._data = data
            self.rowcount = 1

        def fetchone(self):
            return self._data

        def fetchall(self):
            return [self._data] if self._data else []

    class FakeConn:
        def execute(self, q, params):
            executed_queries.append((q, params))
            if 'INSERT INTO' in q:
                return FakeCursor({'id': 101})
            return FakeCursor({'count': 5})

    wrapper = PostgresConnectionWrapper(FakeConn())

    # Insert test -> ? replaced with %s, RETURNING id appended, datetime('now') translated
    cursor = wrapper.execute(
        "INSERT INTO files (title, created_at) VALUES (?, datetime('now'))",
        ('My Test File',)
    )
    assert cursor.lastrowid == 101
    q_str, q_params = executed_queries[0]
    assert '%s' in q_str
    assert '?' not in q_str
    assert 'RETURNING id' in q_str
    assert "TO_CHAR(NOW(), 'YYYY-MM-DD HH24:MI:SS')" in q_str

    # Select test
    sel_cursor = wrapper.execute("SELECT * FROM files WHERE id = ?", (101,))
    assert '%s' in executed_queries[1][0]
    assert 'RETURNING' not in executed_queries[1][0]

    # Integrity error simulation
    class FailingConn:
        def execute(self, q, params):
            raise Exception("duplicate key value violates unique constraint")

    failing_wrapper = PostgresConnectionWrapper(FailingConn())
    with pytest.raises(DatabaseIntegrityError):
        failing_wrapper.execute("INSERT INTO folders (name) VALUES (?)", ("Duplicate",))











