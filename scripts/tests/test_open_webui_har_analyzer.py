"""Regression tests for the Open WebUI HAR analyzer.

Open WebUI v0.14.3 calls inlet filters after it removes `files` from every message.
The chat's files are in `__metadata__`, and saved chats carry an <attached_files> tag in the text.
"""
import asyncio
import importlib.util
import json
import logging
from pathlib import Path
import sys
import types
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
FILTER_PATH = ROOT / 'my-apps/ai/open-webui/functions/har-analyzer-function.py'
OWNER = {'id': 'owner'}
MARKER = '# HAR FORENSIC REPORT'


def har(host, status=503):
    entry = {
        'time': 40,
        'request': {'method': 'GET', 'url': f'https://{host}/api', 'headers': []},
        'response': {'status': status, 'headers': [], 'content': {'mimeType': 'application/json', 'text': '{}'}},
        'timings': {'wait': 30},
    }
    return json.dumps({'log': {'entries': [entry]}})


STORED = {
    'first': har('zebra.example.com'),
    'second': har('yak.example.com'),
    'broken': har('broken.example.com', status=None),
    'not-json': 'plain text',
}


class Files:
    @staticmethod
    async def get_file_by_id_and_user_id(file_id, user_id):
        if file_id == 'db-error':
            raise RuntimeError('database is locked')
        if user_id != OWNER['id'] or file_id not in STORED:
            return None
        return types.SimpleNamespace(data={'status': 'completed', 'content': STORED[file_id]})


def upload(file_id, name='Capture.HAR'):
    return {'type': 'file', 'id': file_id, 'url': file_id, 'name': name, 'file': {'data': {'status': 'completed'}}}


def user(text, *file_ids):
    tags = ''.join(f'<file type="file" id="{i}" url="{i}" name="Capture.HAR"/>\n' for i in file_ids)
    return {'role': 'user', 'content': f'<attached_files>\n{tags}</attached_files>\n\n{text}' if tags else text}


def run(*messages, files=(), as_user=OWNER):
    spec = importlib.util.spec_from_file_location('har_filter', FILTER_PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    module = types.ModuleType('open_webui.models.files')
    module.Files = Files
    fakes = {'open_webui': types.ModuleType('open_webui'), 'open_webui.models': types.ModuleType('open_webui.models')}
    with mock.patch.dict(sys.modules, {**fakes, 'open_webui.models.files': module}):
        body = {'messages': list(messages)}
        metadata = {'files': list(files) or None}
        return asyncio.run(mod.Filter().inlet(body, __user__=as_user, __metadata__=metadata))['messages']


class HarAnalyzerTests(unittest.TestCase):
    def test_upload_gets_report_after_the_question(self):
        [message] = run(user('Which host failed?', 'first'), files=[upload('first')])
        question, report = message['content'].split(MARKER)
        self.assertIn('Which host failed?', question)
        self.assertIn('id="first"', question)
        self.assertIn('zebra.example.com', report)

    def test_follow_up_puts_the_same_report_in_the_original_message(self):
        first = run(user('Which host failed?', 'first'), files=[upload('first')])
        later = run(user('Which host failed?', 'first'), {'role': 'assistant', 'content': 'zebra'}, user('Why?'), files=[upload('first')])
        self.assertEqual(later[0], first[0])
        self.assertEqual(later[2]['content'], 'Why?')

    def test_only_the_newest_har_gets_a_report(self):
        messages = run(user('One', 'first'), user('Two', 'second'), files=[upload('first'), upload('second')])
        self.assertNotIn(MARKER, messages[0]['content'])
        self.assertIn('yak.example.com', messages[1]['content'])

    def test_unusable_newest_har_does_not_fall_back_to_an_older_one(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        messages = [user('One', 'first'), user('Two', 'broken')]
        self.assertEqual(run(*map(dict, messages), files=[upload('first'), upload('broken')]), messages)

    def test_chat_without_file_tags_gets_report_on_the_last_message(self):
        messages = run(user('One'), user('Two'), files=[upload('first')])
        self.assertEqual(messages[0]['content'], 'One')
        self.assertIn(MARKER, messages[1]['content'])

    def test_image_parts_survive(self):
        image = {'type': 'image_url', 'image_url': {'url': 'x'}}
        message = {'role': 'user', 'content': [{'type': 'text', 'text': 'Look'}, image]}
        [message] = run(message, files=[upload('first')])
        self.assertIn(MARKER, message['content'][0]['text'])
        self.assertEqual(message['content'][1:], [image])

    def test_pasted_har_is_replaced_by_its_report(self):
        compact = har('paste.example.com')
        for text in (compact, json.dumps(json.loads(compact), indent=2)):
            with self.subTest(text=text[:10]):
                [message] = run(user(text))
                self.assertIn(MARKER, message['content'])
                self.assertNotIn('"log"', message['content'])

    def test_unusable_or_foreign_files_leave_the_chat_unchanged(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        for file_id, as_user in (('broken', OWNER), ('not-json', OWNER), ('missing', OWNER), ('db-error', OWNER), ('first', {'id': 'other'})):
            with self.subTest(file_id=file_id, as_user=as_user):
                self.assertEqual(run(user('Hi'), files=[upload(file_id)], as_user=as_user), [user('Hi')])

    def test_other_chats_are_unchanged(self):
        for message in (user('Hi'), {'role': 'user', 'content': None}):
            with self.subTest(message=message):
                self.assertEqual(run(dict(message), files=[upload('first', 'notes.txt')]), [message])


if __name__ == '__main__':
    unittest.main()
