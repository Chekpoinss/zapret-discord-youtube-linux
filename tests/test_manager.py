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

    def test_every_original_strategy_all_game_modes(self):
        for mode in ['disabled','all','tcp','udp']:
            with patch.object(service,'settings',return_value={'mode':mode,'tcp':'1024-1934,1936-65535','udp':'2000-65535'}):
                for file in manager.files():
                    with self.subTest(mode=mode,file=file.name):
                        ports,args=service.check(file,True)
                        self.assertIn('443',ports['tcp'])
                        self.assertEqual(args.count('--new'),file.read_text().count('--new'))
                        self.assertFalse(any('%' in a or a.startswith('--wf-') for a in args))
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
    def test_failed_download_does_not_overwrite_ip_list(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(manager,'SRC',pathlib.Path(tmp)),patch.object(manager,'fetch',return_value=b'<html>error</html>'),contextlib.redirect_stdout(io.StringIO()):
            p=pathlib.Path(tmp)/'lists'; p.mkdir(); f=p/'ipset-all.txt'; f.write_text('1.2.3.0/24\n')
            with self.assertRaises(ValueError): manager.ip_update()
            self.assertEqual(f.read_text(),'1.2.3.0/24\n')
    def test_main_menu_matches_original_entries(self):
        with contextlib.redirect_stdout(io.StringIO()) as buf: manager.menu()
        original=(service.SRC/'service.bat').read_text()
        for number,label in __import__('re').findall(r'echo\s+(\d+)\. ([^\n\[]+)',original.split(':: LOAD USER LISTS')[0]):
            self.assertIn(number+'. '+label.strip(),buf.getvalue())

class RecoveryTests(unittest.TestCase):
    def test_failed_restart_restores_previous_config(self):
        import subprocess, shutil
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp); target=root/'config'
            original='NFQWS_ENABLE=1\nMODE_FILTER=hostlist\nNFQWS_PORTS_TCP=443\nNFQWS_PORTS_UDP=443\nIFACE_LAN=\nNFQWS_OPT="old"\n'
            target.write_text(original)
            calls=[]
            def fake_run(args):
                calls.append(args)
                if args[:2]==['sudo','cp']: shutil.copyfile(args[-2],args[-1])
                elif args[:2]==['sudo','install'] and args[-1]==str(target): shutil.copyfile(args[-2],args[-1])
                elif args==['sudo','systemctl','restart','zapret'] and sum(c==args for c in calls)==1:
                    raise subprocess.CalledProcessError(1,args)
            with patch.object(service,'CONFIG',target),patch.object(service,'DATA',root),patch.object(service,'run',side_effect=fake_run),patch.object(service,'check',return_value=({'tcp':'443','udp':'443'},['--filter-tcp=443'])):
                with self.assertRaises(subprocess.CalledProcessError): service.apply(service.SRC/'general.bat')
            self.assertEqual(target.read_text(),original)
            self.assertEqual(sum(c==['sudo','systemctl','restart','zapret'] for c in calls),2)
