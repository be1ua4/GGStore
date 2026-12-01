import sys
import os
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from winpty import PtyProcess
from ggapp import store
from ggapp import terminal


class TerminalTests(unittest.TestCase):
    def test_account_scope_is_passed_without_raw_account_in_arguments(self):
        result,arguments=self.execute_fake('print(\'{"success": true}\')',lambda _:None,arguments=['download'],account_scope='a'*64)
        self.assertIn('--account-scope',arguments)
        self.assertEqual(arguments[arguments.index('--account-scope')+1],'a'*64)
        self.assertTrue(result[-1]['success'])

    def test_invalid_account_scope_never_spawns_backend(self):
        with patch.object(store,'verify_ipatool'),patch.object(store.PtyProcess,'spawn') as spawn:
            with self.assertRaises(ValueError):
                store.run_store(['download'],lambda _:None,threading.Event(),account_scope='not-a-scope')
            spawn.assert_not_called()
    def test_numeric_download_progress_reaches_ui_without_extra_fields(self):
        messages=[]
        script='''
import json
print(json.dumps({'stage':'download_progress','bytes':25,'total':100,'url':'synthetic-secret'}),flush=True)
print(json.dumps({'stage':'download_progress','bytes':101,'total':100}),flush=True)
print(json.dumps({'success':True}),flush=True)
'''
        self.execute_fake(script,lambda _:None,status=messages.append)
        progress=[message for message in messages if isinstance(message,dict)]
        self.assertEqual(progress,[{'stage':'download','bytes':25,'total':100}])

    def test_native_panic_is_converted_to_safe_error(self):
        native_panic = type('PanicException', (BaseException,), {'__module__': 'pyo3_runtime'})
        with patch.object(terminal, 'prepare_console'), patch.object(terminal.PtyProcess, 'spawn', side_effect=native_panic('synthetic-secret')):
            with self.assertRaisesRegex(RuntimeError, 'локальный терминал') as result:
                terminal.spawn_terminal(['synthetic.exe'])
        self.assertNotIn('synthetic-secret', str(result.exception))

    def test_structured_challenge_reaches_gui_and_action_uses_stdin(self):
        requested = []
        def ask(challenge):
            requested.append(challenge)
            return '{"action":"cancel"}'
        script = '''
import json, sys, time
print(json.dumps({'challenge': {'state':'phones', 'phones':[{'id':42, 'label':'Телефон ••••42'}]}}), flush=True)
time.sleep(.04)
sys.stdout.write('enter verification action: '); sys.stdout.flush()
action=json.loads(sys.stdin.readline())
print(json.dumps({'success': action == {'action':'cancel'}}), flush=True)
'''
        result, arguments = self.execute_fake(script, ask)
        self.assertEqual(requested[0]['phones'][0]['id'], 42)
        self.assertTrue(result[-1]['success'])
        self.assertNotIn('cancel', ' '.join(arguments))

    def execute_fake(self, script, ask, cancel=None, arguments=None, **options):
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
            target = Path(folder) / 'fake.py'
            target.write_text(script, encoding='utf-8')
            spawn = PtyProcess.spawn
            captured = []
            def fake_spawn(argv, **kwargs):
                captured.extend(argv)
                return spawn([sys.executable, str(target)], **kwargs)
            with patch.object(store, 'verify_ipatool'), patch.object(store.PtyProcess, 'spawn', fake_spawn):
                result = store.run_store(arguments or ['auth', 'login'], ask, cancel or threading.Event(), **options)
            return result, captured

    def test_real_pseudoterminal_prompts_without_secret_arguments(self):
        requested = []
        def ask(kind):
            requested.append(kind)
            return 'test-secret'
        script = '''
import json, sys, time
for prompt in ('enter Apple ID (email address or phone number): ', 'enter password: ', 'enter 2FA code: '):
    sys.stdout.write(prompt[:10]); sys.stdout.flush(); time.sleep(.04)
    sys.stdout.write(prompt[10:]); sys.stdout.flush()
    if not sys.stdin.readline().strip(): sys.exit(2)
print(json.dumps({'success': True, 'email': 'test@example.com'}), flush=True)
'''
        result, arguments = self.execute_fake(script, ask)
        self.assertEqual(requested, ['email', 'password', 'code'])
        self.assertTrue(result[-1]['success'])
        self.assertNotIn('test-secret', ' '.join(arguments))

    def test_cancel_stalled_child(self):
        cancel = threading.Event()
        timer = threading.Timer(.5, cancel.set)
        timer.start()
        start = time.monotonic()
        try:
            with self.assertRaises(store.Cancelled):
                self.execute_fake('import time; time.sleep(20)', lambda _: None, cancel)
        finally:
            timer.cancel()
        self.assertLess(time.monotonic() - start, 5)

    def test_success_exit_with_error_record_is_failure(self):
        with self.assertRaisesRegex(RuntimeError, 'license required'):
            self.execute_fake('print(\'{"success": false, "error": "license required"}\')', lambda _: None)

    def test_silent_login_times_out_with_live_status(self):
        messages = []
        start = time.monotonic()
        with self.assertRaisesRegex(RuntimeError, 'Процесс остановлен'):
            self.execute_fake('import time; time.sleep(20)', lambda _: None,
                              timeout_seconds=2, idle_seconds=.6, status=messages.append)
        self.assertLess(time.monotonic() - start, 5)
        self.assertTrue(any(' с.' in message for message in messages))

    def test_time_in_secret_dialog_does_not_consume_timeout(self):
        from types import SimpleNamespace
        clock = [0.0]
        chunks = iter(['enter password: ', '{"success": true}\n'])
        def read(_):
            try:
                return next(chunks)
            except StopIteration:
                raise EOFError
        proc = SimpleNamespace(fileobj=SimpleNamespace(settimeout=lambda _: None),
                               read=read, write=lambda _: None,
                               close=lambda **_: None, exitstatus=0)
        def delayed_answer(_):
            clock[0] += 300
            return 'test-secret'
        with patch.object(store, 'verify_ipatool'), \
             patch.object(store.PtyProcess, 'spawn', return_value=proc), \
             patch.object(store.time, 'monotonic', side_effect=lambda: clock[0]):
            result = store.run_store(['auth', 'login'], delayed_answer,
                                     threading.Event(), timeout_seconds=2, idle_seconds=2)
        self.assertTrue(result[-1]['success'])

    def test_source_built_engine_with_empty_isolated_profile(self):
        # Exercise our actual engine without touching a real account.
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
            path = Path(folder)
            env = dict(os.environ, HOMEDRIVE=path.drive,
                       HOMEPATH=str(path)[len(path.drive):], XDG_STATE_HOME=folder,
                       LOCALAPPDATA=folder)
            spawn = PtyProcess.spawn
            def isolated_spawn(argv, **kwargs):
                return spawn(argv, env=env, **kwargs)
            with patch.object(store.PtyProcess, 'spawn', isolated_spawn):
                with self.assertRaisesRegex(RuntimeError, 'Сессия истекла'):
                    store.run_store(['auth', 'info'], lambda _: None, threading.Event())

    def test_engine_never_asks_for_credentials_before_components_exist(self):
        requested=[]
        with tempfile.TemporaryDirectory(dir=Path.cwd()) as folder:
            spawn=PtyProcess.spawn
            def isolated_spawn(argv,**kwargs):
                return spawn(argv,env=dict(os.environ,LOCALAPPDATA=folder),**kwargs)
            with patch.object(store.PtyProcess,'spawn',isolated_spawn):
                with self.assertRaisesRegex(RuntimeError,'Сначала подготовьте компоненты'):
                    store.run_store(['auth','login'],lambda kind: requested.append(kind),threading.Event())
        self.assertEqual(requested,[])
