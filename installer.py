"""Noninteractive configuration of the native upstream engine and Flowseal manager."""
import argparse, ipaddress, json, os, pathlib, re, shutil, subprocess, tempfile
ROOT=pathlib.Path(__file__).resolve().parent
ENGINE=pathlib.Path('/opt/zapret')
APP=pathlib.Path('/opt/flowseal-linux')

def run(args): subprocess.run(list(map(str,args)),check=True)
def privileged(args): run(([] if os.geteuid()==0 else ['sudo'])+list(args))
def distro():
    values={}
    for line in pathlib.Path('/etc/os-release').read_text().splitlines():
        if '=' in line:
            k,v=line.split('=',1); values[k]=v.strip('"')
    return values

def dependencies(info):
    ids={info.get('ID',''),*info.get('ID_LIKE','').split()}
    if ids & {'fedora','rhel'}:
        return [['dnf','install','-y','python3','gcc','make','zlib-devel','libnetfilter_queue-devel','libnfnetlink-devel','libmnl-devel','libcap-devel','nftables','curl','iproute','iputils','util-linux','binutils']]
    if ids & {'debian','ubuntu'}:
        return [['apt-get','update'],['apt-get','install','-y','python3','build-essential','zlib1g-dev','libnetfilter-queue-dev','libnfnetlink-dev','libmnl-dev','libcap-dev','nftables','curl','iproute2','iputils-ping','util-linux']]
    if ids & {'arch','manjaro'}:
        return [['pacman','-S','--needed','--noconfirm','python','gcc','make','zlib','libnetfilter_queue','libnfnetlink','libmnl','libcap','nftables','curl','iproute2','iputils','util-linux']]
    raise ValueError('Supported package managers: Fedora/dnf, Debian/Ubuntu/apt, Arch/pacman')
def valid_interface(value):
    if not re.fullmatch(r'[A-Za-z0-9_.:-]{1,15}',value): raise ValueError('Invalid network interface name')
    return value

def detect_interface(routes,physical):
    candidates=[r for r in routes if r.get('dst')=='default' and r.get('dev') in physical]
    candidates.sort(key=lambda r:r.get('metric',0))
    if candidates: return valid_interface(candidates[0]['dev'])
    if len(physical)==1: return valid_interface(next(iter(physical)))
    raise ValueError('Cannot choose physical WAN interface. Run ./install.sh --interface NAME (see ip -brief link).')
def interface():
    routes=json.loads(subprocess.check_output(['ip','-j','route','show','table','main'],text=True))
    physical={p.name for p in pathlib.Path('/sys/class/net').iterdir() if (p/'device').exists()}
    return detect_interface(routes,physical)

def configure(text,wan):
    values={'FWTYPE':'nftables','NFQWS_ENABLE':'0','MODE_FILTER':'none','FLOWOFFLOAD':'none','IFACE_LAN':'','IFACE_WAN':valid_interface(wan),'IFACE_WAN6':valid_interface(wan),'DISABLE_IPV6':'0','GETLIST':'','TPWS_ENABLE':'0','TPWS_SOCKS_ENABLE':'0'}
    for k,v in values.items():
        pattern=r'^'+k+r'=[^\n]*'
        if re.search(pattern,text,re.M): text=re.sub(pattern,lambda m:k+'='+v,text,flags=re.M)
        else: text+='\n'+k+'='+v+'\n'
    return text

def install_app():
    with tempfile.TemporaryDirectory() as tmp:
        stage=pathlib.Path(tmp)/'app'; stage.mkdir()
        for name in ['service.py','manager.py','service.sh','LICENSE','UPSTREAM.json']:
            shutil.copy2(ROOT/name,stage/name)
        shutil.copytree(ROOT/'flowseal',stage/'flowseal')
        privileged(['mkdir','-p',str(APP)])
        privileged(['cp','-r',str(stage)+'/.',str(APP)])
        privileged(['chmod','-R','a+rX',str(APP)])
        launch=pathlib.Path(tmp)/'zapret-manager'
        launch.write_text('#!/bin/sh\nexec python3 /opt/flowseal-linux/service.py "$@"\n')
        privileged(['install','-m','755',str(launch),'/usr/local/bin/zapret-manager'])

def install_engine(wan):
    with tempfile.TemporaryDirectory() as tmp:
        stage=pathlib.Path(tmp)/'zapret'
        shutil.copytree(ROOT/'upstream',stage,ignore=shutil.ignore_patterns('binaries','config','__pycache__'))
        run(['make','-C',str(stage)])
        (stage/'config').write_text(configure((stage/'config.default').read_text(),wan))
        (stage/'ipset/zapret-hosts-user-exclude.txt').write_text((stage/'ipset/zapret-hosts-user-exclude.txt.default').read_text())
        privileged(['cp','-r',str(stage),str(ENGINE)])
        privileged(['chmod','-R','a+rX',str(ENGINE)])
    privileged(['install','-m','644',str(ENGINE/'init.d/systemd/zapret.service'),'/etc/systemd/system/zapret.service'])
    privileged(['systemctl','daemon-reload'])

def main():
    parser=argparse.ArgumentParser(description='Install Flowseal Linux with automatic nftables/systemd configuration')
    parser.add_argument('--interface',help='Physical WAN interface; normally detected automatically')
    parser.add_argument('--skip-deps',action='store_true',help='Use already installed build dependencies')
    parser.add_argument('--plan',action='store_true',help='Print installation plan without changing the system')
    args=parser.parse_args()
    info=distro(); cmds=dependencies(info)
    exists=(ENGINE/'config').exists()
    print('Flowseal Linux installer\nDistribution:',info.get('PRETTY_NAME',info['ID']))
    if args.plan:
        print('Dependencies:',json.dumps(cmds)); print('Engine:','keep current /opt/zapret configuration' if exists else 'build pinned sources; configure physical WAN + nftables + IPv6')
        print('Manager: /opt/flowseal-linux; command: zapret-manager'); return
    if os.geteuid()==0: raise ValueError('Run ./install.sh as your normal user, without sudo; it will request sudo when needed.')
    if not shutil.which('systemctl'): raise ValueError('This installer requires systemd')
    if not args.skip_deps:
        for cmd in cmds: privileged(cmd)
    wan=valid_interface(args.interface) if args.interface else (None if exists else interface())
    if wan and not (pathlib.Path('/sys/class/net')/wan).exists(): raise ValueError('Network interface does not exist: '+wan)
    if exists:
        if not (ENGINE/'nfq/nfqws').exists(): raise ValueError('Incomplete /opt/zapret found. Restore or move it before installing.')
        print('Keeping existing engine, strategy and service settings.')
    else:
        if ENGINE.exists(): raise ValueError('/opt/zapret already exists without config; move it aside before retrying.')
        print('Physical WAN:',wan); install_engine(wan)
    install_app()
    if not exists:
        import service
        service.ensure_workspace()
        # Use newly installed engine, not a build-tree binary.
        service.apply(service.SRC/'general.bat',enable=True)
    print('\nReady. Open the original-style menu with: zapret-manager\nDefault strategy: general (change using 1. Install Service).')
if __name__=='__main__':
    try: main()
    except (ValueError,OSError,subprocess.CalledProcessError) as e:
        raise SystemExit('Installation failed: '+str(e))
