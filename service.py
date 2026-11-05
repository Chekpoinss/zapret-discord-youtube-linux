#!/usr/bin/env python3
"""Linux adapter for Flowseal BAT strategies. Never executes Windows commands."""
import json, pathlib, re, shlex, subprocess, sys, shutil, datetime, uuid, os, tempfile
ROOT=pathlib.Path(__file__).resolve().parent
SRC=ROOT/'flowseal'
DATA=pathlib.Path(os.environ.get('ZAPRET_MANAGER_STATE_DIR',str(pathlib.Path(os.environ.get('XDG_STATE_HOME',str(pathlib.Path.home()/'.local/state')))/'zapret-manager')))
STATE=DATA/'settings.json'
NF=os.environ.get('ZAPRET_NFQWS','/opt/zapret/nfq/nfqws')
CONFIG=pathlib.Path('/opt/zapret/config')
def ensure_workspace():
    global SRC
    DATA.mkdir(parents=True,exist_ok=True)
    destination=DATA/'flowseal'
    if not destination.exists():
        with tempfile.TemporaryDirectory(dir=DATA) as tmp:
            staged=pathlib.Path(tmp)/'flowseal'
            shutil.copytree(ROOT/'flowseal',staged)
            for name in ['list-general-user.txt','list-exclude-user.txt','ipset-exclude-user.txt']:
                (staged/'lists'/name).touch(exist_ok=True)
            staged.rename(destination)
    SRC=destination

def run(args):
    return subprocess.run(args, check=True)
def settings():
    data=json.loads(STATE.read_text()) if STATE.exists() else {}
    data.setdefault('mode', 'all' if data.get('game') else 'disabled')
    for key,value in {'tcp':'1024-65535','udp':'1024-65535','updates':False,'strategy':'general.bat'}.items(): data.setdefault(key,value)
    return data
def save(data):
    STATE.parent.mkdir(parents=True,exist_ok=True)
    tmp=STATE.with_suffix('.tmp'); tmp.write_text(json.dumps(data,indent=2)); tmp.replace(STATE)
def convert(file):
    state=settings()
    text=file.read_text(encoding='utf-8-sig').replace('^\n',' ')
    text=text.split('winws.exe"',1)[1]
    text=text.replace('^!', '!')
    text=text.replace('%BIN%',str(SRC/'bin')+'/').replace('%LISTS%',str(SRC/'lists')+'/')
    text=text.replace('%GameFilterTCP%',state['tcp'] if state['mode'] in ('all','tcp') else '12').replace('%GameFilterUDP%',state['udp'] if state['mode'] in ('all','udp') else '12')
    args=shlex.split(text.replace('\\','/'))
    ports={}
    out=[]
    for arg in args:
        if arg.startswith('--wf-'):
            key,value=arg.split('=',1); ports[key[5:]]=value
        else: out.append(arg)
    if any('%' in a for a in out): raise ValueError('Неизвестная BAT-переменная')
    return ports,out

def check(file,quiet=False):
    ports,args=convert(file)
    result=subprocess.run([NF,'--qnum=200','--dry-run',*args],capture_output=True,text=True)
    if not quiet: print(result.stdout+result.stderr)
    if result.returncode: raise ValueError('Стратегия несовместима с установленным nfqws')
    return ports,args

def apply(file,enable=False):
    ports,args=check(file)
    assets='/opt/zapret/flowseal-'+uuid.uuid4().hex[:12]
    run(['sudo','mkdir','-p',assets])
    for folder in ('bin','lists'):
        run(['sudo','mkdir','-p',assets+'/'+folder])
        for source in (SRC/folder).iterdir():
            if source.is_file() and (folder=='lists' or source.suffix=='.bin'):
                run(['sudo','install','-m','644',str(source),assets+'/'+folder+'/'+source.name])
    args=[a.replace(str(SRC),assets) for a in args]
    target=CONFIG
    old=target.read_text()
    stamp=datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    run(['sudo','cp','--',str(target),str(target)+'.backup-'+stamp])
    # Quote each argument for the upstream shell parser; these paths contain no spaces.
    if any(re.search(r'[\s\'"$`]',a) for a in args): raise ValueError('Неподдерживаемый символ в аргументах')
    values={'NFQWS_ENABLE':'1','MODE_FILTER':'none','NFQWS_PORTS_TCP':ports['tcp'],'NFQWS_PORTS_UDP':ports['udp'],'IFACE_LAN':'','NFQWS_OPT':'"\n'+' '.join(args)+'\n"'}
    for key,value in values.items():
        pattern=r'^'+key+r'=(?:"[\s\S]*?"|[^\n]*)'
        old=re.sub(pattern,lambda m:key+'='+value,old,count=1,flags=re.M)
    DATA.mkdir(parents=True,exist_ok=True)
    staged=DATA/'config.pending'
    staged.write_text(old)
    run(['bash','-n',str(staged)])
    try:
        run(['sudo','install','-m','644',str(staged),str(target)])
        run(['sudo','systemctl','restart','zapret'])
    except BaseException:
        run(['sudo','cp',str(target)+'.backup-'+stamp,str(target)])
        run(['sudo','systemctl','restart','zapret']); raise
    if enable: run(['sudo','systemctl','enable','zapret'])
    state=settings(); state['strategy']=file.name; save(state)
    print('Применено:',file.stem,'; резервная копия:',str(target)+'.backup-'+stamp)

if __name__=='__main__':
    ensure_workspace()
    sys.modules['service']=sys.modules[__name__]
    import manager
    sys.exit(manager.validate_all() if '--check-all' in sys.argv else manager.main())
