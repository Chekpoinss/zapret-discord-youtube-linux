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
        original=(installer.ROOT/'upstream2/config.default').read_text()
        result=installer.configure(original,'wlan0')
        for value in ['FWTYPE=nftables','NFQWS2_ENABLE=0','MODE_FILTER=none','IFACE_LAN=','IFACE_WAN=wlan0','IFACE_WAN6=wlan0','DISABLE_IPV6=0','GETLIST=','TPWS_ENABLE=0']:
            self.assertIn('\n'+value+'\n',result)
        subprocess.run(['bash','-n'],input=result,text=True,check=True)
        self.assertEqual(result,installer.configure(result,'wlan0'))
    def test_existing_engine_not_reconfigured(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine=pathlib.Path(tmp); (engine/'config').write_text('custom configuration\n'); (engine/'nfq2').mkdir(); (engine/'nfq2/nfqws2').touch()
            with patch.object(installer,'ENGINE',engine),patch.object(installer.os,'geteuid',return_value=1000),patch.object(installer,'install_app') as app,patch.object(installer,'install_engine') as install,patch.object(installer,'interface') as interface,patch.object(sys,'argv',['install.sh','--skip-deps']),contextlib.redirect_stdout(io.StringIO()):
                installer.main()
                app.assert_called_once(); install.assert_not_called(); interface.assert_not_called()
            self.assertEqual((engine/'config').read_text(),'custom configuration\n')
    def test_dependency_lists_include_libcap(self):
        for distro,package in [('fedora','libcap-devel'),('ubuntu','libcap-dev'),('arch','libcap')]:
            self.assertIn(package,installer.dependencies({'ID':distro})[-1])
    def test_dependency_lists_include_process_tools(self):
        for distro,package in [('fedora','procps-ng'),('ubuntu','procps'),('arch','procps-ng')]:
            self.assertIn(package,installer.dependencies({'ID':distro})[-1])
    def test_build_copy_keeps_ip2net_and_mdig_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=pathlib.Path(tmp); source=root/'source'; target=root/'target'
            for directory,output in [('ip2net','ip2net'),('mdig','mdig'),('nfq2','nfqws2')]:
                folder=source/directory; folder.mkdir(parents=True)
                (folder/'source.c').write_text('source')
                (folder/output).symlink_to('../binaries/my/'+output)
            generated=source/'binaries/my'; generated.mkdir(parents=True)
            (generated/'ip2net').write_text('built binary')
            import shutil
            shutil.copytree(source,target,ignore=installer.ignore_build_artifacts)
            for directory in ('ip2net','mdig','nfq2'):
                self.assertEqual((target/directory/'source.c').read_text(),'source')
                self.assertFalse((target/directory/('nfqws2' if directory=='nfq2' else directory)).is_symlink())
            self.assertFalse((target/'binaries/my').exists())
    def test_workspace_isolated_and_not_reset(self):
        with tempfile.TemporaryDirectory() as tmp,patch.object(service,'DATA',pathlib.Path(tmp)),patch.object(service,'SRC',service.ROOT/'flowseal'):
            service.ensure_workspace()
            file=service.SRC/'lists/list-general-user.txt'; file.write_text('custom.example\n')
            service.ensure_workspace()
            self.assertEqual(file.read_text(),'custom.example\n')
    def test_workspace_upgrade_preserves_user_data_and_backs_up_old_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            data=pathlib.Path(tmp); old=data/'flowseal'
            (old/'.service').mkdir(parents=True)
            (old/'.service/version.txt').write_text('1.9.0\n')
            for relative,content in {
                'lists/list-general-user.txt':'custom.example\n',
                'utils/targets.txt':'CUSTOM="https://example.com"\n',
                'utils/youtube_ws.enabled':'mode=ws-fake\n',
                'bin/ACTIVE_DISCORD_UDP.bin':'active fake',
                'bin/user-extra.bin':'extra fake',
                'general-custom.bat':'custom strategy',
            }.items():
                target=old/relative; target.parent.mkdir(parents=True,exist_ok=True); target.write_text(content)
            state_path=data/'settings.json'
            state_path.write_text(json.dumps({'mode':'udp','tcp':'1000-2000','udp':'3000-4000','strategy':'general-custom.bat','updates':True,'youtube_ws':'ws-fake'}))
            previous_src=service.SRC
            try:
                with patch.object(service,'DATA',data),patch.object(service,'STATE',state_path):
                    service.SRC=service.ROOT/'flowseal'
                    service.ensure_workspace()
                    upgraded=data/'flowseal'
                    self.assertEqual((upgraded/'lists/list-general-user.txt').read_text(),'custom.example\n')
                    self.assertEqual((upgraded/'utils/targets.txt').read_text(),'CUSTOM="https://example.com"\n')
                    self.assertEqual((upgraded/'utils/youtube_ws.enabled').read_text(),'mode=ws-fake\n')
                    self.assertEqual((upgraded/'bin/ACTIVE_DISCORD_UDP.bin').read_text(),'active fake')
                    self.assertEqual((upgraded/'bin/user-extra.bin').read_text(),'extra fake')
                    self.assertEqual((upgraded/'general-custom.bat').read_text(),'custom strategy')
                    self.assertEqual(service.settings()['strategy'],'general-custom.bat')
                    self.assertTrue((upgraded/'utils/check_updates.enabled').exists())
                    backups=list(data.glob('flowseal-1.9.0-backup-*'))
                    self.assertEqual(len(backups),1)
                    self.assertEqual((backups[0]/'lists/list-general-user.txt').read_text(),'custom.example\n')
            finally:
                service.SRC=previous_src
    def test_source_checkout_cli_uses_user_workspace(self):
        import os
        with tempfile.TemporaryDirectory() as tmp:
            env={**os.environ,'ZAPRET_MANAGER_STATE_DIR':tmp}
            result=subprocess.run([sys.executable,str(service.ROOT/'service.py')],input='4\n3\n\n0\n\n0\n',text=True,capture_output=True,env=env,timeout=10)
            self.assertEqual(result.returncode,0,result.stderr)
            self.assertEqual(json.loads((pathlib.Path(tmp)/'settings.json').read_text())['mode'],'tcp')
