"""Project-location data and the existing menu entry; no filesystem writes."""
import unittest
from unittest.mock import patch
import test_ui_processing as helpers
from plugin.ui.project_location import ProjectLocationDialog


class LocationUiTests(unittest.TestCase):
    def test_paths_remain_complete_and_read_only(self):
        project = 'C:/项目/' + '很长的路径/' * 20
        output = project + '成果输出'
        dialog = ProjectLocationDialog(project, output)
        try:
            dialog.show()
            helpers.APP.processEvents()
            self.assertEqual(dialog.project_path.text(), project)
            self.assertEqual(dialog.output_path.text(), output)
            self.assertTrue(dialog.project_path.isReadOnly())
            self.assertTrue(dialog.output_path.isReadOnly())
            dialog.project_path.selectAll()
            self.assertEqual(dialog.project_path.selectedText(), project)
            dialog.close_button.click()
            self.assertFalse(dialog.isVisible())
        finally:
            dialog.close()

    def test_existing_menu_opens_current_project_and_output(self):
        case = helpers.ProcessingUiTests()
        case.setUp()
        try:
            widget = case.widget
            with patch('plugin.widget.ProjectLocationDialog') as dialog:
                widget.project_location_action.trigger()
                dialog.assert_called_once_with(widget.model['root'], widget.output.text(), widget)
                dialog.return_value.exec.assert_called_once()
            self.assertFalse(hasattr(widget, 'logs_button'))
            widget._show_logs()
            self.assertFalse(widget.log_panel.isHidden())
        finally:
            case.tearDown()
            case.doCleanups()
