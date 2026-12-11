import contextlib, io, pathlib, tempfile, unittest, sys
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
import service, manager
class AdapterTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.workspace=tempfile.TemporaryDirectory()
        cls.original_src=service.SRC
        with patch.object(service,'DATA',pathlib.Path(cls.workspace.name)):
            service.ensure_workspace()
        manager.SRC=service.SRC
    @classmethod
    def tearDownClass(cls):
        service.SRC=cls.original_src; manager.SRC=cls.original_src
        cls.workspace.cleanup()

    def test_every_original_strategy_all_game_and_youtube_modes(self):
        for mode in ['disabled','all','tcp','udp']:
            for youtube_ws in service.YOUTUBE_WS_MODES:
                state={'mode':mode,'tcp':'1024-1934,1936-65535','udp':'2000-65535','youtube_ws':youtube_ws}
                with patch.object(service,'settings',return_value=state):
                    for file in manager.files():
                        with self.subTest(mode=mode,youtube_ws=youtube_ws,file=file.name):
                            ports,args=service.check(file,True)
                            self.assertIn('443',ports['tcp'])
                            source=file.read_text()
                            expected=source.count('--new')+(youtube_ws!='disabled')
                            self.assertEqual(args.count('--new'),expected)
                            self.assertFalse(any('%' in a or a.startswith('--wf-') for a in args))
    def test_native_discord_profiles_and_youtube_ws_modes(self):
        file=service.SRC/'general.bat'
        for youtube_ws in service.YOUTUBE_WS_MODES:
            state={'mode':'disabled','tcp':'1024-65535','udp':'1024-65535','youtube_ws':youtube_ws}
            with self.subTest(youtube_ws=youtube_ws),patch.object(service,'settings',return_value=state):
                _,args=service.convert(file)
                self.assertIn('--name=Discord_Voice',args)
                self.assertIn('--name=Discord_Media',args)
                self.assertIn('--lua-init=@../lua/blobs.lua',args)
                self.assertIn('--lua-desync=fake:blob=ACTIVE_DISCORD:repeats=6',args)
                self.assertIn('--lua-desync=fake:blob=ACTIVE_GAME:repeats=12:payload=all',args)
                if youtube_ws=='disabled':
                    self.assertNotIn('--name=GooglevideoWS',args)
                else:
                    self.assertIn('--name=GooglevideoWS',args)
                    self.assertIn('--lua-init=@../lua/wssize-compensate.lua',args)
                    self.assertIn('--lua-init=@../lua/wssize-retry.lua',args)
                if youtube_ws=='ws-fake':
                    self.assertIn('--blob=gz:0x00000000',args)
                    self.assertTrue(any(arg.startswith('--lua-desync=fake:blob=gz:') for arg in args))
    def test_ports_reject_invalid_and_shell_input(self):
        for text in ['0','65536','5-2','1;id','$(id)','1,,2','-1']:
            with self.subTest(text=text),self.assertRaises(ValueError): manager.ports(text)
        self.assertEqual(manager.ports(' 80,443,1024-65535 '),'80,443,1024-65535')
    def test_ipset_cycle_preserves_list(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(manager,'SRC',pathlib.Path(tmp)),contextlib.redirect_stdout(io.StringIO()):
            p=pathlib.Path(tmp)/'lists'; p.mkdir(); f=p/'ipset-all.txt'; original='1.2.3.0/24\n'; f.write_text(original)
            manager.ip_switch(); self.assertEqual(manager.ipstatus(),'none')
            manager.ip_switch(); self.assertEqual(manager.ipstatus(),'any')
            manager.ip_switch(); self.assertEqual(f.read_text(),original)
    def test_interrupted_dpi_run_restores_ipset_from_backup(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(manager,'SRC',pathlib.Path(tmp)):
            root=pathlib.Path(tmp); lists=root/'lists'; lists.mkdir()
            active=lists/'ipset-all.txt'; backup=lists/'ipset-all.test-backup.txt'
            active.write_text('')
            backup.write_text('1.2.3.0/24\n')
            (root/'ipset_switched.flag').write_text('\n')
            manager._restore_interrupted_ipset_test()
            self.assertEqual(active.read_text(),'1.2.3.0/24\n')
            self.assertFalse(backup.exists())
            self.assertFalse((root/'ipset_switched.flag').exists())
    def test_failed_download_does_not_overwrite_ip_list(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(manager,'SRC',pathlib.Path(tmp)),patch.object(manager,'fetch',return_value=b'<html>error</html>'),contextlib.redirect_stdout(io.StringIO()):
            p=pathlib.Path(tmp)/'lists'; p.mkdir(); f=p/'ipset-all.txt'; f.write_text('1.2.3.0/24\n')
            with self.assertRaises(ValueError): manager.ip_update()
            self.assertEqual(f.read_text(),'1.2.3.0/24\n')
    def test_main_menu_matches_original_entries(self):
        with contextlib.redirect_stdout(io.StringIO()) as buf: manager.menu()
        original=(service.SRC/'service.bat').read_text()
        for number,label in __import__('re').findall(r'echo\s+(\d+)\. ([^\n\[]+)',original.split(':: LOAD USER LISTS')[0]):
            if number == '1':
                self.assertRegex(buf.getvalue(),r'1\. (?:Install|Reinstall) Service')
            else:
                self.assertIn(number+'. '+label.strip(),buf.getvalue())

class RecoveryTests(unittest.TestCase):
    def test_successful_apply_switches_from_legacy_service(self):
        import shutil
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp); source=root/'flowseal'; engine=root/'engine'; data=root/'state'
            data.mkdir()
            engine.mkdir()
            for folder in ('bin','lists','lua'):
                (source/folder).mkdir(parents=True)
                (source/folder/'asset.bin').write_bytes(b'asset')
            config=engine/'config'
            config.write_text('NFQWS2_ENABLE=0\nNFQWS2_PORTS_TCP=80,443\nNFQWS2_PORTS_UDP=443\nNFQWS2_OPT="old"\n')
            calls=[]
            states={('is-active','zapret'):True,('is-enabled','zapret'):True,('is-active','zapret2'):False}
            def fake_state(action,name):
                if (action,name)==('is-active','zapret2') and ['sudo','systemctl','restart','zapret2'] in calls:
                    return True
                return states.get((action,name),False)
            def fake_run(args):
                args=list(map(str,args)); calls.append(args)
                if args[:3]==['sudo','cp','--']:
                    shutil.copyfile(args[3],args[4])
                elif args[:2]==['sudo','install'] and args[-1]==str(config):
                    shutil.copyfile(args[-2],args[-1])
            def fake_subprocess(args,**kwargs):
                calls.append(list(map(str,args)))
                return subprocess.CompletedProcess(args,0)
            with patch.object(service,'SRC',source),patch.object(service,'ENGINE',engine), \
                 patch.object(service,'DATA',data),patch.object(service,'CONFIG',config), \
                 patch.object(service,'check',return_value=({'tcp':'443','udp':'443'},[f'--chdir={source / "bin"}','--filter-tcp=443'])), \
                 patch.object(service,'ensure_service_unit'),patch.object(service,'_systemctl_state',side_effect=fake_state), \
                 patch.object(service,'run',side_effect=fake_run),patch.object(service,'settings',return_value={'strategy':'old.bat'}), \
                 patch.object(service,'save') as save,patch.object(service.subprocess,'run',side_effect=fake_subprocess):
                service.apply(source/'general.bat')
            self.assertIn(['sudo','systemctl','stop','zapret'],calls)
            self.assertIn(['sudo','systemctl','restart','zapret2'],calls)
            self.assertIn(['sudo','systemctl','enable','zapret2'],calls)
            self.assertIn(['sudo','systemctl','disable','zapret'],calls)
            self.assertEqual(save.call_args.args[0]['strategy'],'general.bat')
            self.assertIn('NFQWS2_ENABLE=1',config.read_text())

    def test_remove_disables_services_removes_owned_unit_and_stops_processes(self):
        import subprocess
        calls=[]
        unit_path=pathlib.Path('/fake/zapret2.service')
        fragments={manager.core.SERVICE:str(unit_path),manager.core.LEGACY_SERVICE:'/usr/lib/systemd/system/zapret.service'}
        with patch.object(manager,'unit_fragment',side_effect=lambda unit:fragments.get(unit,'')), \
             patch.object(manager,'SYSTEMD_UNIT',unit_path), \
             patch.object(pathlib.Path,'exists',return_value=True), \
             patch.object(manager.core,'run',side_effect=lambda args:calls.append(args)), \
             patch.object(manager.shutil,'which',return_value='/usr/bin/pkill'), \
             patch.object(manager.subprocess,'run',side_effect=lambda args,**kwargs:(calls.append(args) or subprocess.CompletedProcess(args,0))):
            manager.remove()
        self.assertIn(['sudo','systemctl','disable','--now',manager.core.SERVICE],calls)
        self.assertIn(['sudo','systemctl','disable','--now',manager.core.LEGACY_SERVICE],calls)
        self.assertIn(['sudo','rm','-f',str(unit_path)],calls)
        self.assertIn(['sudo','pkill','-x','nfqws2'],calls)
        self.assertIn(['sudo','pkill','-x','nfqws'],calls)

    def test_failed_restart_restores_previous_config(self):
        import subprocess, shutil
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp); target=root/'config'
            original='NFQWS2_ENABLE=1\nMODE_FILTER=none\nNFQWS2_PORTS_TCP=443\nNFQWS2_PORTS_UDP=443\nIFACE_WAN=\nNFQWS2_OPT="old"\n'
            target.write_text(original)
            calls=[]
            def fake_run(args):
                calls.append(args)
                if args[:2]==['sudo','cp']: shutil.copyfile(args[-2],args[-1])
                elif args[:2]==['sudo','install'] and args[-1]==str(target): shutil.copyfile(args[-2],args[-1])
                elif args==['sudo','systemctl','restart','zapret2'] and sum(c==args for c in calls)==1:
                    raise subprocess.CalledProcessError(1,args)
            def fake_subprocess_run(args,**kwargs):
                calls.append(args)
                return subprocess.CompletedProcess(args,0)
            with patch.object(service,'CONFIG',target),patch.object(service,'DATA',root),patch.object(service,'run',side_effect=fake_run),patch.object(service,'check',return_value=({'tcp':'443','udp':'443'},['--filter-tcp=443'])),patch.object(service,'ensure_service_unit'),patch.object(service,'_systemctl_state',side_effect=lambda action,name: (action,name) in [('is-active','zapret'),('is-enabled','zapret')]):
                with patch.object(service.subprocess,'run',side_effect=fake_subprocess_run):
                    with self.assertRaises(subprocess.CalledProcessError): service.apply(service.SRC/'general.bat')
            self.assertEqual(target.read_text(),original)
            self.assertEqual(sum(c==['sudo','systemctl','restart','zapret2'] for c in calls),1)
            self.assertIn(['sudo','systemctl','start','zapret'],calls)
