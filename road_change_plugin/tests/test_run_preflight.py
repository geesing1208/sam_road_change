import io,json,tempfile,unittest,importlib.util
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch,Mock
import test_ui_processing as helpers
from plugin.project_state import ProjectState
ROOT=helpers.ROOT
spec=importlib.util.spec_from_file_location('preflight_gate',ROOT/'code/app/preflight_gate.py')
gate=importlib.util.module_from_spec(spec);spec.loader.exec_module(gate)

class PreflightUiTests(unittest.TestCase):
    def setUp(self):
        self.case=helpers.ProcessingUiTests();self.case.setUp();self.w=self.case.widget;self.c=self.w.controller
    def tearDown(self):
        self.w.busy=False;self.w._preflight_active=False
        self.c._pending_preflight=None;self.c.runner.state='idle'
        self.case.tearDown();self.case.doCleanups()
    def test_open_refresh_import_edit_delete_and_threshold_do_not_preflight(self):
        with patch.object(self.c,'inspect_data') as inspect,patch.object(self.c,'recommend_references') as select,patch.object(self.c,'run') as run:
            self.w.scan();self.case.wait_ready()
            self.w._show_configuration();p=self.case.root/'new.tif';p.touch()
            page=self.w.configuration;page.begin_import([p]);page.remove_period('new')
            page.reference.setCurrentText('2022')
            self.w.parameters['absolute'].setText('4.2');self.w.parameters['absolute'].editingFinished.emit()
            self.w._save_and_check();self.w.check_data()
            inspect.assert_not_called();select.assert_not_called();run.assert_not_called()
        self.assertFalse(self.w.checked);self.assertIn('尚未预检',self.w.data_state.text())
        self.assertNotIn('数据有问题',self.w.data_state.text())
    def test_threshold_changes_do_not_visit_rasters(self):
        from plugin.ui.light_validation import changed_paths
        original=Path.stat
        def stat(p,*args,**kwargs):
            if p.suffix.lower() in {'.tif','.tiff'}: raise AssertionError('threshold visited raster')
            return original(p,*args,**kwargs)
        with patch.object(Path,'stat',stat),patch.object(self.c,'inspect_data') as inspect:
            self.w.parameters['absolute'].setText('5.0');self.w.parameters['absolute'].editingFinished.emit()
            inspect.assert_not_called()
        saved=json.loads((self.case.root/'project_config.json').read_text(encoding='utf8'))
        self.assertEqual(saved['plugin_processing_parameters']['absolute'],'5.0')
    def test_invalid_number_blocks_start_without_model_check(self):
        self.w.parameters['absolute'].setText('nan');self.w.parameters['absolute'].editingFinished.emit()
        with patch.object(self.c,'run') as run:
            self.w._save_check_and_run();run.assert_not_called()
        self.assertIn('有限',self.w.check_note.text())
    def test_explicit_start_only_once_and_no_cleanup_before_ready(self):
        with patch.object(self.c.runner,'start') as start,patch.object(self.c.runner,'missing_runtime',return_value=[]),patch.object(ProjectState,'fresh') as fresh:
            self.w._save_check_and_run();self.w._save_check_and_run()
            start.assert_called_once();fresh.assert_not_called()
            self.assertIn('--plugin-preflight-gate',start.call_args.args[0])
            self.assertTrue(self.w._preflight_active)
    def prepare_pending(self):
        self.w._save_and_check();self.c.runner.state='running';self.c.runner.task_id='test'
        store=ProjectState(self.case.root,self.w.output.text())
        self.c._pending_preflight=dict(data=self.w._data(),store=store,
            configuration=(self.case.root/'project_config.json').read_bytes(),
            report=dict(area_irmad_references=self.w.model['area_irmad_references'],reference_selections={}))
        self.c.project_state=None
        return store
    def test_cancel_ready_keeps_results_and_no_commit(self):
        self.prepare_pending();self.w.busy=True;self.w._preflight_active=True;self.w._preflight_revision=self.w._project_revision
        with patch('plugin.widget.QMessageBox.question',return_value=helpers.QMessageBox.StandardButton.No),patch.object(self.c,'cancel') as cancel,patch.object(ProjectState,'fresh') as fresh:
            self.w._preflight_ready(dict(task_id='test'));cancel.assert_called_once();fresh.assert_not_called()
    def test_stale_revision_rejects_ready(self):
        self.prepare_pending();self.w._preflight_active=True;self.w._preflight_revision=-1
        with patch.object(self.c,'cancel') as cancel,patch.object(ProjectState,'fresh') as fresh:
            self.w._preflight_ready(dict(task_id='test'));cancel.assert_called_once();fresh.assert_not_called()
    def test_external_config_change_blocks_commit(self):
        self.prepare_pending();(self.case.root/'project_config.json').write_text('{}')
        with patch.object(self.c,'cancel'),patch.object(ProjectState,'fresh') as fresh:
            self.assertFalse(self.c._commit_preflight('test'));fresh.assert_not_called()
    def test_save_selection_failure_blocks_cleanup(self):
        self.prepare_pending()
        self.c._pending_preflight['report']['reference_selections']={'北区':{'period':'2020'}}
        with patch.object(self.c,'cancel'),patch('plugin.ui.project_browser.save_configuration',side_effect=OSError('locked')),patch.object(ProjectState,'fresh') as fresh:
            self.assertFalse(self.c._commit_preflight('test'));fresh.assert_not_called()
    def test_preflight_failure_does_not_finish_old_task(self):
        self.prepare_pending();before=(self.case.root/'_work/tasks/latest_pipeline.json').read_bytes()
        with patch.object(ProjectState,'finish') as finish:
            self.c._operation_failed(dict(task_id='test',message='preflight failed',detail='synthetic'))
            finish.assert_not_called()
        self.assertEqual(before,(self.case.root/'_work/tasks/latest_pipeline.json').read_bytes())
    def test_ready_is_verified_before_fresh(self):
        self.prepare_pending()
        with patch.object(self.c.runner.process,'write') as write,patch.object(ProjectState,'fresh') as fresh:
            self.assertTrue(self.c.continue_preflight('test'));self.assertFalse(self.c.continue_preflight('test'))
            fresh.assert_not_called();write.assert_called_once_with(b'{"action":"verify"}\n')

class BackendGateTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.image=self.root/'a.tif';self.image.write_bytes(b'image')
        self.listing=self.root/'a.txt';self.listing.write_text(str(self.image))
        self.area=self.root/'area.shp';self.area.touch()
        self.grids={'A':{'early':self.listing,'late':self.listing}}
        self.args=SimpleNamespace(irmad_reference='{}',run_id='pending')
        self.events=[];self.inspect=Mock(return_value={'warnings':[]})
        self.select=Mock(return_value={'area_irmad_references':{'A':'late'},'reference_selections':{'A':{'period':'late'}},'issues':[]})
    def run_gate(self,stream=None,emit=None):
        gate.await_preflight_approval(self.args,self.grids,{'A':str(self.area)},{},self.root,
            self.inspect,lambda p:[self.image],emit or (lambda k,**e:self.events.append(e)),
            select=self.select,stream=stream or io.StringIO('{"action":"verify"}\n{"action":"continue","run_id":"new"}\n'))
    def test_one_inspection_and_one_selection_then_continue(self):
        self.run_gate();self.inspect.assert_called_once();self.select.assert_called_once()
        self.assertEqual(self.args.run_id,'new')
        self.assertEqual([e['stage'] for e in self.events],['自动选择参考期','preflight-ready','preflight-commit','预检完成'])
    def test_manual_reference_skips_model(self):
        self.args.irmad_reference='{"A":"early"}';self.run_gate();self.select.assert_not_called()
    def test_inspection_error_never_selects_or_readies(self):
        self.inspect.side_effect=ValueError('invalid coverage')
        with self.assertRaisesRegex(ValueError,'coverage'):self.run_gate()
        self.select.assert_not_called();self.assertFalse(self.events)
    def test_selection_error_never_readies(self):
        self.select.return_value={'issues':['not enough roads']}
        with self.assertRaisesRegex(ValueError,'not enough'):self.run_gate()
        self.assertNotIn('preflight-ready',[e['stage'] for e in self.events])
    def test_cancel_before_commit(self):
        with self.assertRaisesRegex(ValueError,'取消'):self.run_gate(io.StringIO('{}\n'))
        self.assertNotIn('preflight-commit',[e['stage'] for e in self.events])
    def test_input_change_during_confirmation_blocks_commit(self):
        def emit(kind,**event):
            self.events.append(event)
            if event['stage']=='preflight-ready':self.image.write_bytes(b'changed')
        with self.assertRaisesRegex(ValueError,'输入文件发生变化'):self.run_gate(emit=emit)
        self.assertNotIn('preflight-commit',[e['stage'] for e in self.events])
    def test_host_disconnect_does_not_continue(self):
        with self.assertRaisesRegex(ValueError,'未获准'):self.run_gate(io.StringIO('{"action":"verify"}\n'))
        self.assertEqual(self.args.run_id,'pending')

if __name__=='__main__':unittest.main()
