"""Exercise the backend's actual Windows masked input, never a real account."""
import os
import time
from pathlib import Path
from winpty import PtyProcess

root=Path(__file__).resolve().parent.parent
import sys
sys.path.insert(0,str(root))
from ggapp.core import PROMPTS,clean_terminal,json_events
from ggapp.terminal import spawn_terminal

exe=root/'vendor/bin/gg-engine-terminal-test.exe'
env=dict(os.environ,GG_TERMINAL_FIXTURE='1')
proc=spawn_terminal([str(exe),'-test.run=^TestGGInteractivePromptFixture$','-test.v'],env=env,dimensions=(30,32000))
proc.fileobj.settimeout(.25)
output=pending='';seen=[];deadline=time.monotonic()+30
answers={'email':'fixture@example.com','password':'fixture-secret-password','code':'123456',
         'verification_action':'{"action":"verify","code":"654321"}'}
try:
    while True:
        if time.monotonic()>deadline:raise RuntimeError('Terminal fixture timed out')
        try:chunk=proc.read(65536)
        except TimeoutError:continue
        except EOFError:break
        output+=chunk;pending+=chunk
        for kind,pattern in PROMPTS:
            if pattern.search(clean_terminal(pending)):
                seen.append(kind);proc.write(answers[kind]+'\r');pending='';break
    assert seen==['email','password','code','verification_action'],seen
    assert 'fixture-secret-password' not in output,'Password echoed in terminal output'
    assert '123456' not in output,'2FA echoed in terminal output'
    assert '654321' not in output,'Structured 2FA action echoed in terminal output'
    assert any(e.get('success') for e in json_events(output)),'No fixture success'
    if len(sys.argv)==3 and sys.argv[1]=='--report':
        import json
        Path(sys.argv[2]).write_text(json.dumps({'terminal_input':'passed',
            'password_echo':False,'code_echo':False,'verification_action_echo':False}),encoding='utf-8')
    if sys.stdout is not None:
        print('Actual Go masked input: passed; password/2FA not echoed.')
finally:proc.close(force=True)
