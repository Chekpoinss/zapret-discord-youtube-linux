import contextlib, io, json, pathlib, subprocess, sys, tempfile, unittest
from unittest.mock import patch
sys.path.insert(0,str(pathlib.Path(__file__).resolve().parents[1]))
import installer, service
class InstallerTests(unittest.TestCase):
    def test_physical_route_preferred_over_vpn(self):
        routes=[{'dst':'default','dev':'tun0','metric':0},{'dst':'default','dev':'enp3s0','metric':100},{'dst':'default','dev':'wlan0','metric':600}]
        self.assertEqual(installer.detect_interface(routes,{'enp3s0','wlan0'}),'enp3s0')
    def test_ambiguous_route_requires_override(self):
        with self.assertRaises(ValueError): installer.detect_interface([],{'eth0','wlan0'})
        self.assertEqual(installer.detect_interface([],{'eth0'}),'eth0')
    def test_config_no_router_no_remote_lists(self):
        original=(installer.ROOT/'upstream/config.default').read_text()
        result=installer.configure(original,'wlan0')
        for value in ['FWTYPE=nftables','IFACE_LAN=','IFACE_WAN=wlan0','DISABLE_IPV6=0','GETLIST=','TPWS_ENABLE=0']:
            self.assertIn('\n'+value+'\n',result)
        subprocess.run(['bash','-n'],input=result,text=True,check=True)
        self.assertEqual(result,installer.configure(result,'wlan0'))
    def test_existing_engine_not_reconfigured(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine=pathlib.Path(tmp); (engine/'config').write_text('custom configuration\n'); (engine/'nfq').mkdir(); (engine/'nfq/nfqws').touch()
            with patch.object(installer,'ENGINE',engine),patch.object(installer.os,'geteuid',return_value=1000),patch.object(installer,'install_app') as app,patch.object(installer,'install_engine') as install,patch.object(installer,'interface') as interface,patch.object(sys,'argv',['install.sh','--skip-deps']),contextlib.redirect_stdout(io.StringIO()):
                installer.main()
                app.assert_called_once(); install.assert_not_called(); interface.assert_not_called()
            self.assertEqual((engine/'config').read_text(),'custom configuration\n')
    def test_dependency_lists_include_libcap(self):
        for distro,package in [('fedora','libcap-devel'),('ubuntu','libcap-dev'),('arch','libcap')]:
            self.assertIn(package,installer.dependencies({'ID':distro})[-1])
    def test_workspace_isolated_and_not_reset(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(service,'DATA',pathlib.Path(tmp)),patch.object(service,'SRC',service.ROOT/'flowseal'):
            service.ensure_workspace()
            file=service.SRC/'lists/list-general-user.txt'; file.write_text('custom.example\n')
            service.ensure_workspace()
            self.assertEqual(file.read_text(),'custom.example\n')
    def test_source_checkout_cli_uses_user_workspace(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            env={**os.environ,'ZAPRET_MANAGER_STATE_DIR':tmp}
            result=subprocess.run([sys.executable,str(service.ROOT/'service.py')],input='4\n3\n\n0\n\n0\n',text=True,capture_output=True,env=env,timeout=10)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(json.loads((pathlib.Path(tmp)/'settings.json').read_text())['mode'],'tcp')
