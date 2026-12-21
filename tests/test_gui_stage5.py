"""Offscreen PySide6 GUI tests for Stage 5 (ChartsPanel and ScenariosPanel)."""

from __future__ import annotations

from PySide6.QtCore import QPointF
from PySide6.QtWidgets import QApplication
import pytest

from src.engine import BlockType
from src.gui import configure_qt_plugins
from src.gui.canvas.block_item import PortRole
from src.gui.main_window import MainWindow
from src.gui.theme import apply_theme
from src.i18n import set_language


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    configure_qt_plugins()
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
        apply_theme(app)
    return app


class TestChartsPanel:
    def test_all_four_views_render_across_presets(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.show()
        win.bottom_tabs.setCurrentIndex(2)
        cp = win.charts_panel

        for preset_id, expect_active_lna in (
            ("single_conv_with_lna", True),
            ("dual_conv_with_lna", True),
            ("single_conv_no_lna", False),
        ):
            win.load_preset(preset_id)
            qapp.processEvents()
            for view_idx in range(4):
                cp.chart_combo.setCurrentIndex(view_idx)
                qapp.processEvents()
                if view_idx == 2:
                    assert cp.hyp_lna_nf_spin.isVisible() is (not expect_active_lna)
                else:
                    assert not cp.hyp_lna_nf_spin.isVisible()
                assert len(cp.figure.axes) >= 1

        # Adjusting hypothetical LNA NF on View 2 triggers clean redraw
        win.load_preset("single_conv_no_lna")
        cp.chart_combo.setCurrentIndex(2)
        cp.hyp_lna_nf_spin.setValue(2.5)
        qapp.processEvents()
        assert len(cp.figure.axes) == 2

        win.close()

    def test_empty_and_zero_kelvin_edge_cases(self, qapp: QApplication) -> None:
        win = MainWindow()
        cp = win.charts_panel

        # Empty / blocked topology
        win.new_empty_topology()
        qapp.processEvents()
        for view_idx in range(4):
            cp.chart_combo.setCurrentIndex(view_idx)
            qapp.processEvents()
            assert len(cp.figure.axes) == 1

        # Noiseless TA=0 K, NF=0 dB -> infinite SNR & G/T without Matplotlib crash
        sc = win.scene
        b_ant = sc.add_new_block(BlockType.RX_ANTENNA, QPointF(80, 200), auto_insert_on_wire=False)
        b_lna = sc.add_new_block(BlockType.LNA, QPointF(300, 200), auto_insert_on_wire=False)
        b_ant.noise_temp_k = 0.0
        b_lna.set_noise_figure_db(0.0)
        sc.connect_ports(
            sc.block_items[b_ant.id].ports[PortRole.SIGNAL_OUT],
            sc.block_items[b_lna.id].ports[PortRole.SIGNAL_IN],
        )
        qapp.processEvents()
        for view_idx in range(4):
            cp.chart_combo.setCurrentIndex(view_idx)
            qapp.processEvents()
            assert len(cp.figure.axes) >= 1

        win.close()

    def test_main_window_renders_tabs_2_and_3_pixmaps(self, qapp: QApplication) -> None:
        win = MainWindow()
        win.show()

        for tab_idx in (2, 3):
            win.bottom_tabs.setCurrentIndex(tab_idx)
            qapp.processEvents()
            win.repaint()
            pixmap = win.grab()
            assert not pixmap.isNull()

        win.close()


class TestScenariosPanel:
    def test_scenario_1_cascaded_stages_add_remove_and_load(self, qapp: QApplication) -> None:
        win = MainWindow()
        sp = win.scenarios_panel
        sp.scenario_tabs.setCurrentIndex(0)
        qapp.processEvents()

        # Pre-solved Worked Problem 1 defaults
        res = sp.s1_last_result
        assert res is not None
        assert res.t_comp_k == pytest.approx(2082.06, abs=0.1)
        assert res.required_g1_db == pytest.approx(11.95, abs=0.05)
        assert "2082.06 K" in sp.s1_steps_text.toPlainText()

        # Add and remove a stage row; Remove disables when down to 1 row
        assert sp.s1_stages_table.rowCount() == 3
        assert sp.s1_remove_btn.isEnabled()
        sp.s1_add_btn.click()
        assert sp.s1_stages_table.rowCount() == 4
        sp.s1_solve_btn.click()
        assert sp.s1_last_result is not None and len(sp.s1_last_result.stages) == 4
        sp.s1_remove_btn.click()
        assert sp.s1_stages_table.rowCount() == 3
        assert sp.s1_remove_btn.isEnabled()
        sp.s1_remove_btn.click()
        sp.s1_remove_btn.click()
        assert sp.s1_stages_table.rowCount() == 1
        assert not sp.s1_remove_btn.isEnabled()
        sp.s1_add_btn.click()
        assert sp.s1_stages_table.rowCount() == 2
        assert sp.s1_remove_btn.isEnabled()

        # Reset and load solved topology onto canvas
        sp.s1_reset_btn.click()
        qapp.processEvents()
        assert sp.s1_stages_table.rowCount() == 3
        assert sp.s1_remove_btn.isEnabled()
        sp.s1_load_solved_btn.click()
        qapp.processEvents()
        assert win.last_analysis is not None
        stage1 = win.scene.topology.get_block("stage_1")
        assert stage1 is not None
        assert stage1.gain_db == pytest.approx(11.95, abs=0.05)

        win.close()

    def test_scenario_2_preamp_comparison_presets_and_canvas_load(
        self, qapp: QApplication
    ) -> None:
        win = MainWindow()
        sp = win.scenarios_panel
        sp.scenario_tabs.setCurrentIndex(1)
        qapp.processEvents()

        # Worked Problem 2 defaults
        res = sp.s2_last_result
        assert res is not None
        assert res.with_lna_before_line.nf_comp_db == pytest.approx(6.78, abs=0.05)
        assert res.without_lna.nf_comp_db == pytest.approx(19.0, abs=0.05)
        assert sp.s2_compare_table.rowCount() == 3
        assert "LNA Before Line" in sp.s2_compare_table.item(0, 0).text()

        # Slides 75-76 button
        sp.s2_preset_slides_btn.click()
        qapp.processEvents()
        res_slides = sp.s2_last_result
        assert res_slides is not None
        assert res_slides.with_lna_before_line.t_sys_k == pytest.approx(30.79, abs=0.05)
        assert res_slides.with_lna_after_line.t_sys_k == pytest.approx(54.35, abs=0.05)

        # Load all 3 variants onto canvas
        sp.s2_preset_wp2_btn.click()
        sp.s2_load_before_btn.click()
        qapp.processEvents()
        assert [b.id for b in win.scene.topology.ordered_signal_chain()] == [
            "ant",
            "lna",
            "line",
            "rx",
        ]
        sp.s2_load_none_btn.click()
        qapp.processEvents()
        assert [b.id for b in win.scene.topology.ordered_signal_chain()] == ["ant", "line", "rx"]
        sp.s2_load_after_btn.click()
        qapp.processEvents()
        assert [b.id for b in win.scene.topology.ordered_signal_chain()] == [
            "ant",
            "line",
            "lna",
            "rx",
        ]

        win.close()

    def test_scenario_3_lna_sizing_feasible_and_infeasible(self, qapp: QApplication) -> None:
        win = MainWindow()
        sp = win.scenarios_panel
        sp.scenario_tabs.setCurrentIndex(2)
        qapp.processEvents()

        # Worked Problem 3 defaults
        res = sp.s3_last_result
        assert res is not None
        assert res.is_feasible
        assert res.required_lna_gain_db == pytest.approx(5.13, abs=0.05)
        assert sp.s3_load_solved_btn.isEnabled()

        # Load solved chain onto canvas and confirm SNR_out target is reached
        sp.s3_load_solved_btn.click()
        qapp.processEvents()
        assert win.last_analysis is not None
        assert win.last_analysis.snr_out_db == pytest.approx(res.target_snr_out_db, abs=0.05)

        # Infeasible target (25 dB improvement exceeds physical ceiling)
        sp.s3_target_dsnr_spin.setValue(25.0)
        sp.s3_solve_btn.click()
        qapp.processEvents()
        assert sp.s3_last_result is not None
        assert not sp.s3_last_result.is_feasible
        assert not sp.s3_load_solved_btn.isEnabled()
        assert "INFEASIBLE" in sp.s3_summary_lbl.text()

        # Reset restores feasible state
        sp.s3_reset_btn.click()
        qapp.processEvents()
        assert sp.s3_last_result is not None and sp.s3_last_result.is_feasible
        assert sp.s3_load_solved_btn.isEnabled()

        win.close()

    def test_scenario_3_double_sign_noiseless_baseline_and_chart_ceiling(
        self, qapp: QApplication
    ) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        try:
            sp = win.scenarios_panel
            sp.scenario_tabs.setCurrentIndex(2)
            qapp.processEvents()

            # High-NF LNA gives negative ceiling without "+-" double sign
            sp.s3_lna_nf_spin.setValue(25.0)
            sp.s3_solve_btn.click()
            qapp.processEvents()
            summary = sp.s3_summary_lbl.text()
            steps_html = sp.s3_steps_text.toHtml()
            assert "INFEASIBLE TARGET" in summary
            assert "-5.01 dB" in summary
            assert "+-" not in summary
            assert "+-" not in steps_html
            assert '<img src="data:image/png;base64,' in steps_html
            assert "<div class='eq-line'><code>" not in steps_html

            # Ideal noiseless baseline (0 K) with 0 dB NF LNA -> no "+∞" / "+inf" ceiling comparison
            sp.s3_ta_spin.setValue(0.0)
            sp.s3_line_loss_spin.setValue(0.0)
            sp.s3_rx_nf_spin.setValue(0.0)
            sp.s3_lna_nf_spin.setValue(0.0)
            sp.s3_solve_btn.click()
            qapp.processEvents()
            summary_0k = sp.s3_summary_lbl.text()
            html_0k = sp.s3_steps_text.toHtml()
            assert "INFEASIBLE TARGET" in summary_0k
            assert "&gt; +∞" not in summary_0k
            assert "+inf" not in summary_0k
            assert "+-" not in summary_0k
            assert "+inf" not in html_0k
            assert "+-" not in html_0k
            assert '<img src="data:image/png;base64,' in html_0k
            assert "<div class='eq-line'><code>" not in html_0k

            # Ideal noiseless baseline (0 K) with noisy LNA -> clean infeasible card, no math domain error
            sp.s3_lna_nf_spin.setValue(2.0)
            sp.s3_solve_btn.click()
            qapp.processEvents()
            summary_0k_noisy = sp.s3_summary_lbl.text()
            assert "INFEASIBLE TARGET" in summary_0k_noisy
            assert "Input Error" not in summary_0k_noisy
            assert "math domain error" not in summary_0k_noisy

            # Greek language mode renders cleanly without "+-" or "+inf"
            win.set_language_mode("el", persist=False)
            sp.s3_lna_nf_spin.setValue(0.0)
            sp.s3_solve_btn.click()
            qapp.processEvents()
            el_summary_0k = sp.s3_summary_lbl.text()
            assert "ΑΝΕΦΙΚΤΟΣ ΣΤΟΧΟΣ" in el_summary_0k
            assert "+inf" not in el_summary_0k
            assert "+-" not in el_summary_0k

            sp.s3_reset_btn.click()
            sp.s3_lna_nf_spin.setValue(25.0)
            sp.s3_solve_btn.click()
            qapp.processEvents()
            el_summary_neg = sp.s3_summary_lbl.text()
            assert "ΑΝΕΦΙΚΤΟΣ ΣΤΟΧΟΣ" in el_summary_neg
            assert "-5.01 dB" in el_summary_neg
            assert "+-" not in el_summary_neg

            # ChartsPanel View 2 ceiling label must not show "+-" when LNA is noisier than downstream chain
            win.set_language_mode("en", persist=False)
            win.load_preset("single_conv_no_lna")
            win.bottom_tabs.setCurrentIndex(2)
            cp = win.charts_panel
            cp.chart_combo.setCurrentIndex(2)
            cp.hyp_lna_nf_spin.setValue(25.0)
            qapp.processEvents()
            ax2 = cp.figure.axes[1]
            legend_texts = [t.get_text() for t in ax2.get_legend().get_texts()]
            ceiling_texts = [t for t in legend_texts if "Ceiling" in t]
            assert ceiling_texts
            assert all("+-" not in t for t in ceiling_texts)
            assert any("-" in t and "dB" in t for t in ceiling_texts)
        finally:
            win.set_language_mode("en", persist=False)
            set_language("en")
            win.close()
