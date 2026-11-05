"""Terminal interface ported from Flowseal/service.bat, with Linux backends."""
import concurrent.futures, datetime, difflib, hashlib, ipaddress, json, os, pathlib, re, shutil, subprocess, tempfile
import service as core
ROOT,SRC=core.ROOT,core.SRC
VERSION=re.search(r'LOCAL_VERSION=([^"\s]+)',(SRC/'service.bat').read_text()).group(1)
BASE='https://raw.githubusercontent.com/Flowseal/zapret-discord-youtube/refs/heads/main/'
def clear():
    if os.isatty(1): print('\033[2J\033[H',end='')
def pause(): input('\nPress Enter to continue . . .')
def files():
    return sorted(SRC.glob('general*.bat'),key=lambda f:re.sub(r'\d+',lambda m:m[0].zfill(8),f.name))
def select(items,prompt='Input option (default: 0): '):
    for i,x in enumerate(items,1): print(f'  {i}. {x}')
    print('  0. Exit\n')
    v=input(prompt).strip() or '0'
    if v=='0': return None
    n=int(v)
    if not 1<=n<=len(items): raise ValueError('Invalid choice')
    return n-1
def pending(): print('Restart the zapret to apply the changes: 1. Install Service → select current strategy')
def ipstatus():
    lines=(SRC/'lists/ipset-all.txt').read_text().strip()
    return 'any' if not lines else 'none' if '203.0.113.113/32' in lines else 'loaded'
def menu():
    s=core.settings(); mode=s['mode']
    game='disabled' if mode=='disabled' else 'enabled ('+{'all':'TCP and UDP','tcp':'TCP','udp':'UDP'}[mode]+')'
    current=s['strategy'].removesuffix('.bat')
    print(f'''
  ZAPRET SERVICE MANAGER v{VERSION}
  {current}
  ----------------------------------------

  :: SERVICE
     1. Install Service
     2. Remove Services
     3. Check Status

  :: SETTINGS
     4. Game Filter         [{game}]
     5. IPSet Filter        [{ipstatus()}]
     6. Auto-Update Check   [{'enabled' if s['updates'] else 'disabled'}]
     7. Replace active fakes

  :: UPDATES
     8. Update IPSet List
     9. Update Hosts File
     10. Check for Updates

  :: TOOLS
     11. Run Diagnostics
     12. Run Tests

  ----------------------------------------
     0. Exit
''')
def install():
    print('Pick one of the options:')
    fs=files(); n=select([f.name for f in fs])
    if n is not None: core.apply(fs[n],enable=True)
def remove():
    # Keep upstream unit and files so Install Service can restore service without reinstalling.
    core.run(['sudo','systemctl','disable','--now','zapret'])
    subprocess.run(['sudo','systemctl','disable','--now','zapret-list-update.timer'])
    print('Services disabled and stopped. Program files retained for reinstallation.')
def status():
    print('Service strategy:',core.settings()['strategy'])
    subprocess.run(['systemctl','status','zapret','--no-pager'])
def ports(value):
    value=value.replace(' ','') or '1024-65535'
    if not re.fullmatch(r'\d+(?:-\d+)?(?:,\d+(?:-\d+)?)*',value): raise ValueError('Invalid ports/ranges')
    for item in value.split(','):
        nums=list(map(int,item.split('-')))
        if not 1<=nums[0]<=nums[-1]<=65535: raise ValueError('Invalid ports/ranges')
    return value
def game():
    while True:
        clear(); s=core.settings()
        print('Select game filter option:')
        for i,(mode,label) in enumerate(zip(['disabled','all','tcp','udp'],['Disable','TCP and UDP','TCP','UDP']),1):
            print(f'  {i}. '+('* ' if s['mode']==mode else '  ')+label)
        print(f"\n  5. Change TCP port range (current: {s['tcp']})\n  6. Change UDP port range (current: {s['udp']})\n  7. Change TCP and UDP port ranges\n\n  0. Exit\n")
        c=input('Select option (0-7, default: 0): ') or '0'
        if c=='0': return
        if c in ('1','2','3','4'): s['mode']=['disabled','all','tcp','udp'][int(c)-1]
        elif c in ('5','6','7'):
            print('Changing ports (example: 1024-1934,1936-65535, default: 1024-65535)')
            value=ports(input('Enter ports/ranges: '))
            for key in (['tcp','udp'] if c=='7' else ['tcp'] if c=='5' else ['udp']): s[key]=value
        else: continue
        core.save(s); pending(); pause()
def ip_switch():
    p=SRC/'lists/ipset-all.txt'; backup=p.with_suffix('.txt.backup'); mode=ipstatus()
    if mode=='loaded': shutil.copy2(p,backup); p.write_text('203.0.113.113/32\n')
    elif mode=='none': p.write_text('')
    elif backup.exists(): shutil.copy2(backup,p)
    else: raise ValueError('No backup to restore. Update list from service menu first')
    print('Switched to',ipstatus()); pending()
def toggle_updates():
    s=core.settings(); s['updates']=not s['updates']; core.save(s)
    print('Enabling check updates...' if s['updates'] else 'Disabling check updates...')
def replace_fakes():
    fs=sorted(p for p in (SRC/'bin').glob('*.bin') if not p.name.startswith('ACTIVE_'))
    def current(name):
        data=(SRC/'bin'/name).read_bytes()
        return next((p.stem for p in fs if p.read_bytes()==data),'(custom)')
    print('Enter the fake type number and the fake file number to replace it with.\nExample: 1 4 (replaces Discord UDP with fake file under number 4)\n         2 1 (replaces GameFilter UDP with fake file under number 1)\n\nPress ENTER or 0 to return.\n\n  ----------------------------------------\n\nFake types:')
    print('  1. Discord UDP     (current: '+current('ACTIVE_DISCORD_UDP.bin')+')')
    print('  2. GameFilter UDP  (current: '+current('ACTIVE_GAME_UDP.bin')+')\n\nFake files:')
    for i,f in enumerate(fs,1): print(f'  {i}. {f.stem}')
    value=input('\nEnter choice: ').strip()
    if not value or value=='0': return
    a,b=map(int,value.split())
    if a not in (1,2) or not 1<=b<=len(fs): raise ValueError('Invalid choice')
    target=SRC/'bin'/('ACTIVE_DISCORD_UDP.bin' if a==1 else 'ACTIVE_GAME_UDP.bin')
    shutil.copy2(target,target.with_suffix('.bin.backup')); shutil.copy2(fs[b-1],target); pending()
def fetch(url):
    result=subprocess.run(['curl','--fail','--location','--silent','--show-error','--connect-timeout','8','--max-time','25',url],capture_output=True)
    if result.returncode: raise ValueError(result.stderr.decode(errors='replace'))
    return result.stdout

def ip_update():
    print('Updating ipset-all...')
    data=fetch(BASE+'.service/ipset-service.txt').decode('utf-8-sig')
    count=0
    for line in data.splitlines():
        line=line.split('#')[0].strip()
        if line: ipaddress.ip_network(line,strict=False); count+=1
    if not count: raise ValueError('Downloaded IP list is empty')
    p=SRC/'lists/ipset-all.txt'; shutil.copy2(p,p.with_suffix('.txt.backup'))
    tmp=p.with_suffix('.tmp'); tmp.write_text(data); tmp.replace(p)
    print('Updated',count,'networks'); pending()
def hosts_update():
    print('Downloading hosts entries...')
    data=fetch(BASE+'.service/hosts').decode('utf-8-sig')
    entries=[]
    for line in data.splitlines():
        clean=line.split('#')[0].strip()
        if not clean: continue
        parts=clean.split(); ipaddress.ip_address(parts[0])
        if len(parts)<2 or any(not re.fullmatch(r'[A-Za-z0-9_.-]+',v) for v in parts[1:]): raise ValueError('Invalid hosts file')
        entries.append(clean)
    if not entries: raise ValueError('Downloaded hosts entries are empty')
    start='# BEGIN Flowseal Linux'; end='# END Flowseal Linux'
    target=pathlib.Path('/etc/hosts'); old=target.read_text()
    base=re.sub(re.escape(start)+r'.*?'+re.escape(end)+r'\n?', '',old,flags=re.S)
    new=base.rstrip()+'\n\n'+start+'\n'+'\n'.join(entries)+'\n'+end+'\n'
    print(''.join(difflib.unified_diff(old.splitlines(True),new.splitlines(True),fromfile='/etc/hosts',tofile='proposed /etc/hosts')))
    if input('Apply these hosts entries? (Y/N, default: N): ').lower()!='y': return
    stamp=datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    core.run(['sudo','cp','/etc/hosts','/etc/hosts.flowseal-backup-'+stamp])
    with tempfile.NamedTemporaryFile(mode='w') as f:
        f.write(new); f.flush(); core.run(['sudo','install','-m','644',f.name,'/etc/hosts'])
    subprocess.run(['resolvectl','flush-caches'])
def updates():
    data=json.loads(fetch('https://api.github.com/repos/Flowseal/zapret-discord-youtube/releases/latest'))
    print('Installed upstream version:',VERSION,'\nLatest upstream release:',data['tag_name'],'\n'+data['html_url'])
    print('Latest version installed.' if data['tag_name'].lstrip('v')==VERSION else 'A different upstream release is available.')
    print('Source directory:',SRC,'\nUpdates are checked only; the running strategy is retained.')
def diagnostics():
    status()
    print('\nNetwork interfaces / routes:')
    subprocess.run(['ip','-brief','address']); subprocess.run(['ip','route','show','default'])
    print('\nRecent service log:'); subprocess.run(['journalctl','-u','zapret','-n','25','--no-pager'])
    print('\nFirewall rules:'); subprocess.run(['sudo','nft','list','table','inet','zapret'])
    print('\nProfile validation:'); validate_all()
def validate_all():
    failed=0
    for f in files():
        try: core.check(f,True); print('PASS',f.name)
        except ValueError as e: failed+=1; print('FAIL',f.name,e)
    return failed

def endpoints():
    return re.findall(r'^\s*(\w+)\s*=\s*"([^"]+)"', (SRC/'utils/targets.txt').read_text(), re.M)
def probe(item):
    key,url=item
    if url.startswith('PING:'):
        p=subprocess.run(['ping','-c','1','-W','2',url[5:]],capture_output=True)
        return key,'PING OK' if p.returncode==0 else 'PING FAIL'
    p=subprocess.run(['curl','--noproxy','*','--silent','--show-error','--location','--output','/dev/null','--connect-timeout','4','--max-time','8','--write-out','%{http_code}',url],capture_output=True,text=True)
    return key,('TLS/HTTP '+p.stdout if p.returncode==0 else 'FAIL '+p.stderr.strip())
def network_test():
    print('Direct network probes (proxy environment bypassed). HTTP status is not a playback/voice test.')
    with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
        results=list(pool.map(probe,endpoints()))
    for key,result in results: print(f'{key:24} {result}')
    return results

def tests():
    print('1. Standard tests\n2. DPI checkers (upstream blockcheck)\n3. Validate all configs\n0. Exit')
    c=input('Select option: ')
    if c=='1':
        print('1. Current config\n2. All configs\n0. Exit'); mode=input('Select option: ')
        if mode=='1': network_test()
        elif mode=='2':
            print('All configs test switches the running strategy temporarily, then restores it. Disconnect VPN first.')
            if input('Start? (Y/N, default: N): ').lower()!='y': return
            # Save complete active config. Immutable assets ensure rollback also restores fake/list versions.
            config=pathlib.Path('/opt/zapret/config').read_text(); state=core.settings()
            active=subprocess.run(['systemctl','is-active','--quiet','zapret']).returncode==0
            enabled=subprocess.run(['systemctl','is-enabled','--quiet','zapret'],stdout=subprocess.DEVNULL).returncode==0
            report=[]
            try:
                for f in files():
                    print('\nTesting',f.name); core.apply(f); report.append({'strategy':f.name,'results':network_test()})
            finally:
                with tempfile.NamedTemporaryFile(mode='w') as tmp:
                    tmp.write(config); tmp.flush(); core.run(['sudo','install','-m','644',tmp.name,'/opt/zapret/config'])
                core.save(state)
                core.run(['sudo','systemctl','restart' if active else 'stop','zapret'])
                core.run(['sudo','systemctl','enable' if enabled else 'disable','zapret'])
                path=core.DATA/('tests-'+datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'.json'); path.write_text(json.dumps(report,indent=2)); print('Results:',path)
    elif c=='2':
        print('Runs the native upstream DPI strategy tester. It asks for target domains and test options.')
        core.run(['sudo','bash','/opt/zapret/blockcheck.sh'])
    elif c=='3': validate_all()
def rollback():
    backups=sorted(pathlib.Path('/opt/zapret').glob('config.backup-*'),reverse=True)
    i=select([p.name for p in backups])
    if i is not None:
        core.run(['sudo','cp',str(backups[i]),'/opt/zapret/config']); core.run(['sudo','systemctl','restart','zapret'])
def main():
    for name in ['list-general-user.txt','list-exclude-user.txt','ipset-exclude-user.txt']:
        (SRC/'lists'/name).touch(exist_ok=True)
    if core.settings()['updates']:
        try: updates()
        except ValueError as e: print('Update check failed:',e)
        pause()
    actions={'1':install,'2':remove,'3':status,'4':game,'5':ip_switch,'6':toggle_updates,'7':replace_fakes,'8':ip_update,'9':hosts_update,'10':updates,'11':diagnostics,'12':tests,'r':rollback}
    while True:
        try:
            clear(); menu(); choice=input('   Select option (0-12): ').strip()
            if choice=='0': return 0
            if choice in actions: clear(); actions[choice](); pause()
        except (ValueError,OSError,subprocess.CalledProcessError) as e: print('Error:',e); pause()
        except KeyboardInterrupt: print('\nCancelled.'); pause()
        except EOFError: return 0
