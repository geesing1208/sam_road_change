"""Automatic configuration persistence and explicit check-to-run; synthetic projects."""
import json,os
from pathlib import Path
from unittest.mock import patch
import unittest
import test_ui_processing as helpers
from plugin.project_state import ProjectState
from plugin.ui.project_browser import scan_project
from plugin.ui.configuration_impact import describe_changes

class AutoSaveTests(unittest.TestCase):
    def setUp(self):
        self.case=helpers.ProcessingUiTests();self.case.setUp();self.w=self.case.widget;self.page=self.w.configuration
    def tearDown(self):
        self.case.tearDown();self.case.doCleanups()

    def test_import_edit_delete_move_and_reopen_auto_save_without_running(self):
        self.w._show_configuration()
        with patch.object(self.w.controller,'run') as run,patch('plugin.widget.QMessageBox.question') as confirmation:
            self.page.add_area('new')
            for name in ['scene_1','scene_2','scene_10']:
                p=self.case.root/(name+'.tif');p.touch();self.page.begin_import([p])
            self.assertEqual(len(scan_project(self.case.root)['periods']),9)
            self.page.move_period(2,0)
            saved=scan_project(self.case.root)
            self.assertEqual(saved['period_order'],'input')
            self.assertEqual([r[1] for r in saved['periods'] if r[0]=='new'],['scene_10','scene_1','scene_2'])
            self.page.edit_period('scene_10');self.page.period_name.setText('renamed');self.page.period_name.editingFinished.emit()
            self.assertEqual([r[1] for r in scan_project(self.case.root)['periods'] if r[0]=='new'],['renamed','scene_1','scene_2'])
            self.page._ask_delete_period('scene_1')
            self.assertEqual([r[1] for r in scan_project(self.case.root)['periods'] if r[0]=='new'],['renamed','scene_2'])
            run.assert_not_called();confirmation.assert_not_called()
        self.w._load_project(self.case.root);self.case.wait_ready()
        self.page.area.setCurrentText('new')
        self.assertEqual([self.page.periods.item(i,0).text() for i in range(2)],['renamed','scene_2'])
        self.assertTrue(self.page.save_button.isHidden())

    def test_cancel_file_picker_and_close_keep_persisted_config(self):
        before=(self.case.root/'project_config.json').read_bytes()
        with patch('plugin.ui.data_configuration.QFileDialog.getOpenFileNames',return_value=([],'')):self.page.add_period_button.click()
        self.assertEqual((self.case.root/'project_config.json').read_bytes(),before)
        self.page.add_area('persisted');self.w.close()
        self.assertIn(['persisted',''],scan_project(self.case.root)['areas'])

    def test_failed_auto_save_keeps_edit_and_retries(self):
        before=(self.case.root/'project_config.json').read_bytes()
        with patch('plugin.widget.save_configuration',side_effect=OSError('simulated permission error')):
            self.page.add_area('retry')
        self.assertEqual((self.case.root/'project_config.json').read_bytes(),before)
        self.assertTrue(self.w._draft_dirty)
        self.assertIn(['retry',''],self.page.inputs()['areas'])
        self.assertIn('自动保存失败',self.page.draft_status.text())
        self.assertFalse(self.page.save_button.isHidden())
        self.page.save_button.click()
        self.assertIn(['retry',''],scan_project(self.case.root)['areas']);self.assertFalse(self.w._draft_dirty)

    def test_truth_impact_visible_and_existing_results_untouched(self):
        marker=self.case.root/'review-preserve.json';marker.write_text('unchanged')
        state=ProjectState(self.case.root);before_results=state.results()
        self.page.area.setCurrentText('北区');self.page.remove_period('2022')
        self.assertIn('真值关联',self.page.draft_status.text())
        self.assertIn('2020 → 20250118',self.page.pair_preview.text())
        self.assertEqual(state.results(),before_results);self.assertEqual(marker.read_text(),'unchanged')

    def test_only_explicit_save_and_run_continues(self):
        with patch.object(self.w.controller,'run') as launch:
            self.w.check_data();self.case.wait_ready();launch.assert_not_called()
            self.w._save_check_and_run();launch.assert_called_once()
            self.assertEqual(launch.call_args.args[0],'all')
            self.w.busy=False;self.w._preflight_active=False

    def test_failed_requested_check_clears_future_run(self):
        self.w.parameters['absolute'].setText('-2')
        with patch.object(self.w.controller,'run') as launch:
            self.w._save_check_and_run();launch.assert_not_called()
            self.w.parameters['absolute'].setText('2');self.w.check_data();launch.assert_not_called()
        self.assertIsNone(self.w._run_after_check)

    def test_existing_results_keep_run_confirmation(self):
        with patch('plugin.widget.QMessageBox.question') as confirm,patch.object(self.w.controller,'run') as run:
            self.w._restart();run.assert_called_once();confirm.assert_not_called()
            self.w.busy=False;self.w._preflight_active=False
        # The destructive confirmation is tested after preflight-ready in test_run_preflight.

    def test_file_content_change_still_invalidates_results_signature(self):
        self.w._save_and_check();self.case.wait_ready();store=ProjectState(self.case.root)
        path=Path(self.w.model['periods'][0][-1]);before=store.configuration_signature();info=path.stat()
        path.write_bytes(path.read_bytes().replace(b'2020',b'2021'));os.utime(path,ns=(info.st_atime_ns,info.st_mtime_ns))
        self.assertNotEqual(before,store.configuration_signature())

    def test_user_tif_and_txt_sources_survive_save_and_reopen(self):
        from plugin.ui.project_browser import display_source
        self.page.add_area('sources')
        first=self.case.root/'first.tif';second=self.case.root/'second.tif'
        first.touch();second.touch()
        self.page.begin_import([first])
        self.page.set_period(None,'multi',str(first)+'\n'+str(second))
        listing=self.case.root/'chosen.txt';listing.write_text(str(first),encoding='utf-8')
        self.page.begin_import([listing])
        model=scan_project(self.case.root)
        self.page.load(model);self.page.area.setCurrentText('sources')
        rows={self.page.periods.item(i,0).text():self.page.periods.item(i,1) for i in range(self.page.periods.rowCount())}
        self.assertIn(str(first),rows['first'].text());self.assertNotIn('_lists',rows['first'].text())
        self.assertEqual(rows['multi'].toolTip(),str(first)+'\n'+str(second))
        self.assertIn(str(listing),rows['chosen'].text())
        for area,name,source in model['periods']:
            if area=='sources':self.assertTrue(Path(source).suffix=='.txt')
