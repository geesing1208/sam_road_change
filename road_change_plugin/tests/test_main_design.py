"""Main-page layout, evaluation states and host isolation; synthetic files only."""
import json
import os
from pathlib import Path
import unittest

import test_ui_processing as helpers
from PySide6.QtCore import Qt
from PySide6.QtGui import QFont, QFontDatabase, QPalette, QColor
from PySide6.QtWidgets import QWidget, QVBoxLayout, QPushButton, QGroupBox
from plugin.ui.appearance import dock_style
from plugin.ui.home_design import InfoCard

APP = helpers.APP


class MainDesignTests(unittest.TestCase):
    def setUp(self):
        self.old_font = APP.font()
        font_path = Path(os.environ.get('SystemRoot', 'C:/Windows')) / 'Fonts/msyh.ttc'
        if font_path.is_file():
            font_id = QFontDatabase.addApplicationFont(str(font_path))
            families = QFontDatabase.applicationFontFamilies(font_id)
            if families:
                APP.setFont(QFont(families[0], 9))
        self.case = helpers.ProcessingUiTests()
        self.case.setUp()
        self.w = self.case.widget
        self.w.show()

    def tearDown(self):
        if hasattr(self, 'host'):
            self.w.setParent(None)
            self.host.close()
        self.case.tearDown()
        self.case.doCleanups()
        APP.setFont(self.old_font)

    def settle(self, width=820, height=600):
        self.w.resize(width, height)
        for _ in range(4):
            APP.processEvents()
        from PySide6.QtTest import QTest
        QTest.qWait(20)

    def report(self, value):
        path = self.case.root / 'design-report.json'
        path.write_text(json.dumps(value), encoding='utf-8')
        self.w.metric_cards.refresh(path)
        return path

    def test_expanded_evaluation_is_accessible_with_chinese_font(self):
        self.w.result_group.toggle.setChecked(True)
        self.report({'metrics': [{'class': 'all', 'change_recall': .876, 'change_precision': .912,
            'road_centerline_completeness': .894, 'centerline_mean_offset_px': 1.25,
            'change_type_accuracy': .93}]})
        self.settle()
        self.assertEqual(self.w.scroll.horizontalScrollBar().maximum(), 0)
        self.assertEqual(self.w.metric_cards.columns, 5)
        for control in (self.w.review_button, self.w.locate_button,
                        self.w.metric_cards, self.w.report_button):
            self.w.scroll.ensureWidgetVisible(control)
            self.settle()
            top_left = control.mapTo(self.w.scroll.viewport(), control.rect().topLeft())
            bottom_right = control.mapTo(self.w.scroll.viewport(), control.rect().bottomRight())
            self.assertTrue(self.w.scroll.viewport().rect().contains(top_left))
            self.assertTrue(self.w.scroll.viewport().rect().contains(bottom_right))
        for card in (self.w.project_group, self.w.processing_group):
            self.assertIsInstance(card, InfoCard)
            self.assertNotIsInstance(card, QGroupBox)

    def test_narrow_layout_has_no_horizontal_overflow_and_keeps_primary_action(self):
        self.w.result_group.toggle.setChecked(True)
        self.w._reset_results()
        self.w._set_current(None)
        self.w._project_operation = {}
        self.w._update_controls()
        for width in (300, 360, 680, 820, 1280, 300):
            self.settle(width)
            self.assertEqual(self.w.scroll.horizontalScrollBar().maximum(), 0)
            self.assertLessEqual(self.w.minimumSizeHint().width(), 300)
            self.assertTrue(self.w.run_button.isVisible())
            self.assertTrue(self.w.rect().contains(self.w.run_button.mapTo(self.w,
                self.w.run_button.rect().bottomRight())))
            cards = self.w.metric_cards.cards
            for i, card in enumerate(cards):
                self.assertTrue(self.w.metric_cards.rect().contains(card.geometry()))
                for other in cards[i + 1:]:
                    self.assertFalse(card.geometry().intersects(other.geometry()))

    def test_missing_zero_partial_invalid_and_unreadable_metrics(self):
        self.w.metric_cards.refresh()
        self.assertEqual(self.w.metric_cards.status.text(), '未评价')
        self.report({'metrics': [{'class': 'all', 'change_recall': 0}]})
        self.assertEqual(self.w.metric_cards.values['recall'].text(), '0.0')
        self.assertEqual(self.w.metric_cards.units['recall'].text(), '%')
        self.assertIn('部分指标缺失', self.w.metric_cards.status.text())
        self.report({'metrics': [{'class': 'all', 'change_recall': 1.1}]})
        self.assertEqual(self.w.metric_cards.values['recall'].text(), '异常')
        self.assertEqual(self.w.metric_cards.status.text(), '评价异常')
        for payload in ([], {'metrics': None}, {'metrics': [None]}, {}):
            self.report(payload)
            self.assertEqual(self.w.metric_cards.status.text(), '评价异常')
        path = self.case.root / 'broken.json'
        path.write_text('{bad json')
        self.w.metric_cards.refresh(path)
        self.assertTrue(all(v.text() == '异常' for v in self.w.metric_cards.values.values()))
        self.w.metric_cards.refresh(self.case.root / 'missing.json')
        self.assertEqual(self.w.metric_cards.status.text(), '评价异常')

    def test_configuration_page_pixels_are_unchanged_by_home_theme(self):
        self.w._show_configuration()
        self.settle()
        self.w.setStyleSheet(dock_style(APP.palette(), self.w.font()))
        self.settle()
        before = self.w.configuration.grab().toImage()
        self.w._refresh_appearance()
        self.settle()
        self.assertEqual(self.w.configuration.grab().toImage(), before)

    def test_embedded_host_sibling_palette_and_opt_out(self):
        self.host = host = QWidget()
        layout = QVBoxLayout(host)
        sibling = QPushButton('宿主操作')
        layout.addWidget(sibling)
        host.show()
        APP.processEvents()
        palette, style = QPalette(sibling.palette()), APP.styleSheet()
        layout.addWidget(self.w)
        self.w.show()
        host.resize(860, 760)
        APP.processEvents()
        self.assertIs(self.w.parentWidget(), host)
        self.assertFalse(self.w.isWindow())
        self.assertEqual(sibling.palette(), palette)
        self.assertEqual(sibling.styleSheet(), '')
        self.assertEqual(APP.styleSheet(), style)
        self.w.setProperty('hostStyled', True)
        self.assertEqual(self.w.styleSheet(), '')
        self.w.setProperty('hostStyled', False)
        self.assertTrue(self.w.styleSheet())
        dark = QPalette(host.palette())
        dark.setColor(QPalette.ColorRole.Base, QColor('#202124'))
        dark.setColor(QPalette.ColorRole.Text, QColor('#f3f4f6'))
        host.setPalette(dark)
        APP.processEvents()
        self.assertIn('#292a2d', self.w.styleSheet())
        self.w.setParent(None)
        host.close()

    def test_running_and_failure_keep_feedback_and_cancel_visible(self):
        self.w._started({'task_id': 'ui-only'})
        self.w._progress({'stage': '道路测宽', 'event': {'kind': 'pipeline', 'grid': '北区', 'period': '2022', 'progress': .45}})
        self.w._show_logs()
        for width in (300, 820):
            self.settle(width)
            self.assertTrue(self.w.cancel_button.isVisible())
            self.assertTrue(self.w.rect().contains(self.w.cancel_button.mapTo(self.w,
                self.w.cancel_button.rect().bottomRight())))
        self.assertEqual(self.w.stages.values[1].text(), '进行中')
        self.w._failed({'message': '写入失败', 'detail': 'Synthetic output error'})
        self.settle()
        self.assertEqual(self.w.process_badge.text(), '失败')
        self.assertTrue(self.w.log_panel.isVisible())
        self.assertEqual(self.w.stages.values[1].text(), '失败')

    def test_results_default_collapsed_and_toggle_preserves_controls(self):
        from PySide6.QtTest import QTest
        self.settle()
        fold = self.w.result_group
        self.assertFalse(fold.toggle.isChecked())
        self.assertFalse(self.w.metric_cards.isVisible())
        self.assertTrue(self.w.configure_button.isVisible())
        self.assertTrue(self.w.stages.isVisible())
        self.assertTrue(self.w.review_button.isVisible())
        self.assertTrue(self.w.locate_button.isVisible())
        self.assertFalse(self.w.result_summary.isVisible())
        self.assertFalse(self.w.configuration_note.isVisible())
        self.assertFalse(self.w.report_button.isVisible())
        collapsed_height = fold.height()
        QTest.mouseClick(fold.toggle, Qt.MouseButton.LeftButton)
        self.settle()
        self.assertTrue(self.w.metric_cards.isVisible())
        self.assertTrue(self.w.review_button.isVisible())
        self.assertTrue(self.w.report_button.isVisible())
        self.assertTrue(self.w.locate_button.isVisible())
        self.assertGreater(fold.height(), collapsed_height)
        self.w._refresh_results()
        self.assertTrue(fold.toggle.isChecked())
        QTest.mouseClick(fold.toggle, Qt.MouseButton.LeftButton)
        self.settle()
        self.w._refresh_results()
        self.assertFalse(fold.toggle.isChecked())
        self.assertFalse(self.w.metric_cards.isVisible())
        QTest.keyClick(fold.toggle, Qt.Key.Key_Space)
        self.settle()
        self.assertTrue(self.w.metric_cards.isVisible())

    def test_folded_metrics_refresh_and_actions_remain_connected(self):
        from unittest.mock import patch
        self.report({'metrics': [{'class': 'all', 'change_recall': .876}]})
        self.assertFalse(self.w.result_group.toggle.isChecked())
        self.w.result_group.toggle.click()
        self.settle()
        self.assertEqual(self.w.metric_cards.values['recall'].text(), '87.6')
        self.w.result_group.toggle.click()
        self.settle()
        self.assertFalse(self.w.metric_cards.isVisible())
        with patch('plugin.widget.QDesktopServices.openUrl', return_value=True) as opened:
            self.w.locate_button.click()
            opened.assert_called_once()
        with patch('plugin.widget.ChangeReviewDialog') as review:
            self.w.review_button.click()
            review.assert_called_once()
            review.return_value.exec.assert_called_once()
        self.assertFalse(self.w.result_group.toggle.isChecked())
        self.w.result_group.toggle.click()
        self.settle()
        with patch('plugin.widget.show_evaluation') as report:
            self.w.report_button.click()
            report.assert_called_once()



    def test_production_actions_follow_state_without_expanding_evaluation(self):
        self.settle()
        self.assertTrue(self.w.review_button.isEnabled())
        self.w.busy = True
        self.w._update_controls()
        self.assertTrue(self.w.review_button.isVisible())
        self.assertFalse(self.w.review_button.isEnabled())
        self.assertTrue(self.w.cancel_button.isVisible())
        self.assertFalse(self.w.result_group.toggle.isChecked())
        self.w.busy = False
        self.w._resume_task = {'action': 'all'}
        self.w._update_controls()
        self.assertFalse(self.w.review_button.isEnabled())
        self.w._resume_task = None
        self.w._reset_results()
        self.w._update_controls()
        self.assertFalse(self.w.review_button.isEnabled())
        self.assertFalse(self.w.locate_button.isEnabled())
        self.assertTrue(self.w.review_button.isVisible())
        self.w.model['root'] = ''
        self.w._update_controls()
        self.assertFalse(self.w.results_panel.isVisible())
        self.assertFalse(self.w.result_group.isVisible())


    def test_processing_actions_have_visible_parent_geometry(self):
        for width in (300, 820):
            self.settle(width)
            for button in (self.w.update_button, self.w.advanced_button):
                self.assertTrue(button.isVisible())
                self.assertTrue(button.parentWidget().rect().contains(button.geometry()))



    def test_reference_content_keeps_control_sizes_and_small_windows_remain_usable(self):
        self.settle(892, 609)
        origin = self.w.review_button.mapTo(self.w.main_page, self.w.review_button.rect().topLeft())
        self.settle(1280, 900)
        self.assertEqual(self.w.main_page.size().toTuple(), (1100, 900))
        self.assertEqual(self.w.review_button.width(), 160)
        self.assertEqual(self.w.review_button.mapTo(self.w.main_page, self.w.review_button.rect().topLeft()), origin)
        self.settle(360, 540)
        self.assertEqual(self.w.scroll.horizontalScrollBar().maximum(), 0)
        self.w.scroll.ensureWidgetVisible(self.w.locate_button)
        self.settle(360, 540)
        self.assertTrue(self.w.scroll.viewport().rect().contains(self.w.locate_button.mapTo(
            self.w.scroll.viewport(), self.w.locate_button.rect().center())))

    def test_standalone_uses_one_header_without_changing_embedded_flags(self):
        from standalone import configure_preview_window
        self.assertFalse(self.w.windowFlags() & Qt.WindowType.FramelessWindowHint)
        configure_preview_window(self.w)
        self.assertTrue(self.w.windowFlags() & Qt.WindowType.FramelessWindowHint)
        self.assertIs(self.w._window_header.widget, self.w)
        self.assertFalse(self.w.windowIcon().isNull())

    def test_trailing_review_action_follows_production_availability(self):
        from unittest.mock import Mock
        callback = Mock()
        self.w.review_button.clicked.disconnect()
        self.w.review_button.clicked.connect(callback)
        self.w.review_button.setEnabled(True)
        self.settle(892, 609)
        self.assertTrue(self.w.result_actions.trailing.isVisible())
        self.w.result_actions.trailing.click()
        callback.assert_called_once()
        self.w.review_button.setEnabled(False)
        self.assertFalse(self.w.result_actions.trailing.isEnabled())


if __name__ == '__main__':
    unittest.main()
