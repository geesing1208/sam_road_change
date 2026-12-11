import copy,json,os,tempfile,sys,unittest
from pathlib import Path
from unittest.mock import patch
os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from PySide6.QtWidgets import QApplication,QPushButton,QMessageBox
from PySide6.QtCore import QPointF
from plugin.ui.data_configuration import DataConfiguration
from plugin.ui.project_browser import pairs,save_configuration,scan_project
from plugin.ui.configuration_impact import describe_changes
APP=QApplication.instance() or QApplication([])

class SequenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)
        self.page=DataConfiguration(lambda:None,lambda:None,lambda:None);self.addCleanup(self.page.close)
        rows=[]
        for name in ['scene_10','scene_2','scene_1']:
            p=self.root/(name+'.txt');p.write_text('image.tif');rows.append(['A',name,str(p)])
        self.page.load(dict(root=str(self.root),output=str(self.root/'out'),areas=[['A','']],periods=rows,truths=[],area_irmad_references={'A':'scene_1'}))

    def names(self):return [self.page.periods.item(i,0).text() for i in range(self.page.periods.rowCount())]

    def test_legacy_order_then_move_save_reopen_and_edit(self):
        self.assertEqual(self.names(),['scene_1','scene_2','scene_10'])
        self.assertTrue(self.page.move_period(2,0))
        self.assertEqual(self.names(),['scene_10','scene_1','scene_2'])
        self.assertIn('scene_10 → scene_1',self.page.pair_preview.text())
        model=dict(self.page.inputs(),root=str(self.root),output=str(self.root/'out'))
        save_configuration(model,{})
        reopened=scan_project(self.root);self.assertEqual(reopened['period_order'],'input')
        self.page.load(reopened);self.assertEqual(self.names(),['scene_10','scene_1','scene_2'])
        self.page.set_period('scene_10','renamed',str(self.root/'scene_10.txt'))
        self.assertEqual(self.names(),['renamed','scene_1','scene_2'])
        from plugin.controller import Controller
        c=Controller();self.addCleanup(c.shutdown)
        args=c.build_command('all',dict(self.page.inputs(),output=str(self.root/'out')))
        self.assertEqual(args[args.index('--period-order')+1],'input')
        self.assertEqual([args[i+2] for i,x in enumerate(args) if x=='--period'],self.names())

    def test_truth_reorder_cancel_confirm_and_delete_are_drafts(self):
        gt=self.root/'truth.shp';gt.write_bytes(b'keep')
        self.page.set_truth('scene_1','scene_2',str(gt));before=self.page.inputs()
        with patch('plugin.ui.data_configuration.QMessageBox.question') as q:
            self.assertTrue(self.page.move_period(1,0))
            q.assert_not_called()
        impact=describe_changes(before,self.page.inputs())
        self.assertIn('真值关联',impact);self.assertIn('scene_2 → scene_1',impact)
        self.assertEqual(self.page.inputs()['truths'],[]);self.assertEqual(gt.read_bytes(),b'keep')
        self.page.show();APP.processEvents()
        button=next(b for b in self.page.periods.cellWidget(0,2).findChildren(QPushButton) if b.text()=='删除')
        self.assertTrue(button.isVisible())
        with patch('plugin.ui.data_configuration.QMessageBox.question',return_value=QMessageBox.StandardButton.Yes):button.click()
        self.assertEqual(self.names(),['scene_1','scene_10']);self.assertFalse((self.root/'project_config.json').exists())

    def test_drop_event_maps_to_saved_row_order(self):
        self.page.resize(900,650);self.page.show();APP.processEvents()
        table=self.page.periods;table._drag_row=2
        class Drop:
            def source(self):return table
            def position(self):return QPointF(table.visualItemRect(table.item(0,0)).topLeft())
            def acceptProposedAction(self):self.accepted=True
            def ignore(self):self.accepted=False
        event=Drop();table.dropEvent(event)
        self.assertTrue(event.accepted);self.assertEqual(self.names(),['scene_10','scene_1','scene_2'])

if __name__=='__main__':unittest.main()
