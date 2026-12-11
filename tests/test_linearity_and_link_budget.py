"""Tests for cascaded linearity, downlink link budget, GUI views, and packaging (v1.1.0)."""

from __future__ import annotations

import csv
import importlib.util
import json
import math
import os
from pathlib import Path
import tomllib

from PySide6.QtWidgets import QApplication
import pytest

from src import APP_VERSION
from src.engine import (
    MODCOD_PRESETS,
    BandPassFilterBlock,
    CableBlock,
    LNABlock,
    LocalOscillatorBlock,
    MixerBlock,
    ReceiverTopology,
    RxAntennaBlock,
    analyze_topology,
    build_circuit_derivation,
    build_lab_report_html,
    calculate_cascaded_iip3_dbm,
    calculate_cascaded_p1db_dbm,
    calculate_mds_dbm,
    calculate_sfdr_db,
    compute_downlink_received_power_dbw,
    compute_eb_n0_db,
    db_to_linear,
    export_analysis_csv,
    free_space_path_loss_db,
    get_preset,
    sweep_lna_noise_linearity_tradeoff,
    sweep_rain_fade,
    topology_from_dict,
    topology_to_dict,
    validate_topology,
)
from src.gui import configure_qt_plugins
from src.gui.dialogs import FormulaReferenceDialog
from src.gui.main_window import MainWindow
from src.gui.theme import apply_language, apply_theme, set_language

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture(scope="module")
def qapp() -> QApplication:
    configure_qt_plugins()
    app = QApplication.instance()
    if app is None:
        app = QApplication([])
        apply_theme(app, "dark")
    return app


class TestEngineLinearityAndLinkBudgetMath:
    def test_closed_form_link_budget_and_linearity_helpers(self) -> None:
        # Free-space path loss at 12 GHz over 37,500 km
        fspl = free_space_path_loss_db(12.0e9, 37_500.0)
        assert fspl == pytest.approx(205.512033, abs=1e-4)

        si = compute_downlink_received_power_dbw(
            eirp_dbw=52.0,
            fspl_db=fspl,
            rx_gain_dbi=41.9,
            atm_loss_db=0.3,
            rain_loss_db=1.5,
            misc_loss_db=0.5,
        )
        assert si == pytest.approx(52.0 - fspl - 2.3 + 41.9, abs=1e-9)

        eb_n0 = compute_eb_n0_db(c_n0_db_hz=90.0, bit_rate_bps=20.0e6)
        assert eb_n0 == pytest.approx(90.0 - 10.0 * math.log10(20.0e6), abs=1e-9)

        # Two-stage IIP3 cascade: G1=20 dB (100x), IIP3_1=0 dBm; IIP3_2=10 dBm
        # 1/IIP3_cas = 1/1mW + 100/10mW = 11 / mW -> IIP3_cas = -10*log10(11) dBm
        g1 = db_to_linear(20.0)
        cas_iip3 = calculate_cascaded_iip3_dbm([g1, 10.0], [0.0, 10.0])
        assert cas_iip3 == pytest.approx(-10.0 * math.log10(11.0), abs=1e-6)

        cas_p1db = calculate_cascaded_p1db_dbm([g1, 10.0], [-10.0, 0.0])
        assert cas_p1db == pytest.approx(-10.0 * math.log10(110.0), abs=1e-6)

        mds = calculate_mds_dbm(290.0, 1.0e6)
        assert mds == pytest.approx(-113.975, abs=0.05)

        sfdr = calculate_sfdr_db(-10.0, -100.0)
        assert sfdr == pytest.approx(60.0, abs=1e-9)

    def test_geo_ku_preset_analysis_serialization_csv_and_reports(self, tmp_path: Path) -> None:
        topo = get_preset("geo_ku_link_margin")
        rep = validate_topology(topo)
        assert rep.is_valid
        assert rep.can_simulate

        res = analyze_topology(topo)
        assert res.linearity is not None
        assert res.link_budget is not None
        assert res.link_budget.is_link_closed
        assert res.link_budget.link_margin_db > 10.0
        assert res.linearity.sfdr_db > 55.0

        # JSON round-trip preserves both linearity and link-budget parameters
        payload = topology_to_dict(topo)
        restored = topology_from_dict(payload)
        res2 = analyze_topology(restored)
        assert res2.linearity == res.linearity
        assert res2.link_budget == res.link_budget

        # Legacy JSON (pre-v1.1.0 without link_budget_* or iip3_dbm) loads cleanly
        legacy = json.loads(json.dumps(payload))
        for b_dict in legacy["blocks"]:
            for k in (
                "link_budget_enabled",
                "eirp_dbw",
                "slant_range_km",
                "iip3_dbm",
                "p1db_in_dbm",
            ):
                b_dict.pop(k, None)
        legacy_topo = topology_from_dict(legacy)
        legacy_res = analyze_topology(legacy_topo)
        assert legacy_res.linearity is None
        assert legacy_res.link_budget is None

        # CSV export preserves 19-column [Stage-by-Stage Breakdown] as final section
        csv_path = tmp_path / "geo_ku.csv"
        export_analysis_csv(res, csv_path)
        rows = list(csv.reader(csv_path.read_text(encoding="utf-8").splitlines()))
        headers = [r[0] for r in rows if r and r[0].startswith("[")]
        assert "[Linearity & Dynamic Range]" in headers
        assert "[Downlink Link Margin]" in headers
        assert headers[-1] == "[Stage-by-Stage Breakdown]"
        stage_header = rows[rows.index(["[Stage-by-Stage Breakdown]"]) + 1]
        assert len(stage_header) == 19

        # Derivations & reports (EN & EL)
        for lang_code in ("en", "el"):
            set_language(lang_code)
            try:
                deriv = build_circuit_derivation(topo, res)
                assert len(deriv.sections) >= 7
                html_str = build_lab_report_html(topo, res, rep, app_version=APP_VERSION)
                if lang_code == "en":
                    assert "Cascaded Linearity" in html_str
                    assert "Downlink Link Budget" in html_str
                else:
                    assert "Αθροιστική Γραμμικότητα" in html_str
                    assert "Ισοζύγιο Σύνδεσης Καθόδου" in html_str
            finally:
                set_language("en")

    def test_validator_rules_linearity_and_link_budget(self) -> None:
        topo = ReceiverTopology(name="Validator Edge Cases")
        ant = RxAntennaBlock(
            id="ant",
            name="Rx",
            noise_temp_k=50.0,
            gain_dbi=35.0,
            signal_power_dbw=-110.0,
            rf_freq_hz=12.0e9,
            bandwidth_hz=36.0e6,
            link_budget_enabled=True,
            eirp_dbw=20.0,  # Intentionally too weak for 37,500 km -> negative margin
            slant_range_km=37_500.0,
            bit_rate_bps=50.0e6,
            required_eb_n0_db=8.0,
        )
        lna = LNABlock(
            id="lna",
            name="LNA",
            gain_db=20.0,
            noise_figure_db=1.0,
            iip3_dbm=-20.0,
            p1db_in_dbm=-15.0,  # Intentionally >= IIP3 -> P1DB_EXCEEDS_IIP3 warning
        )
        topo.add_block(ant)
        topo.add_block(lna)
        topo.connect("ant", "lna")

        rep = validate_topology(topo)
        codes = {issue.code for issue in rep.issues}
        assert "NEGATIVE_LINK_MARGIN" in codes
        assert "P1DB_EXCEEDS_IIP3" in codes

        # Compression overdrive (P1dB below signal_in_dbm)
        ant2 = RxAntennaBlock(
            id="ant",
            name="Strong Signal Rx",
            noise_temp_k=50.0,
            gain_dbi=35.0,
            signal_power_dbw=-20.0,  # +10 dBm input
            rf_freq_hz=12.0e9,
            bandwidth_hz=36.0e6,
        )
        lna2 = LNABlock(id="lna", name="LNA", gain_db=20.0, noise_figure_db=1.0, p1db_in_dbm=0.0)
        t2 = ReceiverTopology(name="Overdrive")
        t2.add_block(ant2)
        t2.add_block(lna2)
        t2.connect("ant", "lna")
        assert "CHAIN_COMPRESSION_OVERDRIVE" in {i.code for i in validate_topology(t2).issues}

        # Non-finite linearity -> blocking error
        lna2.iip3_dbm = math.nan
        assert "NON_FINITE_LINEARITY" in {i.code for i in validate_topology(t2).errors}

        # Invalid link budget params -> blocking error
        ant_bad = RxAntennaBlock(
            id="ant",
            name="Bad LB",
            noise_temp_k=50.0,
            gain_dbi=35.0,
            signal_power_dbw=-120.0,
            rf_freq_hz=0.0,  # <= 0 invalid when FSPL link budget is enabled
            bandwidth_hz=36.0e6,
            link_budget_enabled=True,
            slant_range_km=0.0,
            bit_rate_bps=-10.0,
        )
        t3 = ReceiverTopology(name="Invalid LB")
        t3.add_block(ant_bad)
        t3.add_block(CableBlock(id="c1", name="Cable", loss_db=1.0))
        t3.connect("ant", "c1")
        rep3 = validate_topology(t3)
        assert not rep3.can_simulate
        assert "INVALID_LINK_BUDGET_PARAMS" in {i.code for i in rep3.errors}

    def test_non_mutating_sweeps(self) -> None:
        topo = get_preset("geo_ku_link_margin")
        orig_dict = topology_to_dict(topo)

        rf_rows = sweep_rain_fade(topo)
        assert len(rf_rows) == 10
        assert rf_rows[0]["link_margin_db"] > rf_rows[-1]["link_margin_db"]
        assert rf_rows[-1]["t_a_k"] > rf_rows[0]["t_a_k"]

        lin_rows = sweep_lna_noise_linearity_tradeoff(topo)
        assert len(lin_rows) >= 15
        assert lin_rows[0]["t_sys_k"] > lin_rows[-1]["t_sys_k"]
        assert lin_rows[0]["iip3_dbm"] > lin_rows[-1]["iip3_dbm"]
        assert topology_to_dict(topo) == orig_dict


class TestGuiIntegrationV110:
    def test_inspector_metrics_charts_and_dialogs_en_el_dark_light(
        self, qapp: QApplication
    ) -> None:
        win = MainWindow()
        win.confirm_unsaved_changes = False
        win.show()
        try:
            win.load_preset("geo_ku_link_margin")
            qapp.processEvents()

            # Stage table preserves 15 columns; linearity & link budget cards visible
            mp = win.metrics_panel
            assert mp.stage_table.columnCount() == 15
            assert mp.linearity_card.isVisible()
            assert mp.link_budget_card.isVisible()
            assert "SFDR" in mp.lin_sfdr_lbl.text()
            assert "CLOSED" in mp.lb_margin_lbl.text()

            # Select Rx Antenna in inspector and test orbit preset + MODCOD editing
            win.scene.focus_block("ant")
            qapp.processEvents()
            insp = win.inspector_panel
            assert insp.link_budget_group.isChecked()
            orig_margin = win.last_analysis.link_budget.link_margin_db

            insp.lb_leo_btn.click()
            qapp.processEvents()
            assert insp.lb_range_spin.value() == pytest.approx(1200.0)
            assert win.last_analysis.link_budget.link_margin_db > orig_margin + 20.0

            # Switch MODCOD preset
            qpsk_8psk_idx = insp.lb_modcod_combo.findText("8PSK 3/4 (DVB-S2)")
            assert qpsk_8psk_idx >= 0
            insp.lb_modcod_combo.setCurrentIndex(qpsk_8psk_idx)
            qapp.processEvents()
            assert insp.lb_req_ebn0_spin.value() == pytest.approx(MODCOD_PRESETS["8psk_3_4"][1])

            # Select LNA and edit IIP3 / P1dB
            win.scene.focus_block("lna")
            qapp.processEvents()
            assert insp.stage_iip3_check.isChecked()
            insp.stage_iip3_spin.setValue(-5.0)
            qapp.processEvents()
            lna_stage = next(s for s in win.last_analysis.stages if s.block_id == "lna")
            assert lna_stage.stage_iip3_dbm == pytest.approx(-5.0)

            # Report charts include 0..6 for geo_ku_link_margin
            assert win._report_chart_indices() == (0, 1, 2, 3, 4, 5, 6)

            # Render all 7 charts across both themes and EN/EL
            win.bottom_tabs.setCurrentIndex(2)
            cp = win.charts_panel
            assert cp.chart_combo.count() == 7
            for theme_mode in ("light", "dark"):
                apply_theme(qapp, theme_mode)
                win.refresh_theme()
                for lang_code in ("el", "en"):
                    apply_language(lang_code)
                    win.retranslate_ui()
                    for idx in (4, 5, 6):
                        cp.chart_combo.setCurrentIndex(idx)
                        qapp.processEvents()
                        assert len(cp.figure.axes) >= 1
                    imgs = cp.render_views_png_bytes((4, 5, 6), dpi=100)
                    assert len(imgs) == 3
                    assert all(png.startswith(b"\x89PNG\r\n\x1a\n") for _, png in imgs)

            # FormulaReferenceDialog keeps 3 tabs
            dlg = FormulaReferenceDialog(win)
            assert dlg.tabs.count() == 3
            dlg.close()
        finally:
            apply_theme(qapp, "dark")
            apply_language("en")
            win.refresh_theme()
            win.retranslate_ui()
            win.close()


class TestAcademicAndPackagingArtifacts:
    def test_pyproject_citation_docs_and_screenshots(self) -> None:
        pyproject_data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
        assert pyproject_data["project"]["name"] == "kelvinrf"
        assert pyproject_data["project"]["version"] == APP_VERSION
        assert pyproject_data["project"]["scripts"]["kelvinrf"] == "src.app:main"

        cff_text = (ROOT / "CITATION.cff").read_text(encoding="utf-8")
        assert f'version: "{APP_VERSION}"' in cff_text
        assert "Kalampoukas" in cff_text

        bench_path = ROOT / "docs" / "verification_benchmarks.md"
        assert bench_path.is_file()
        assert "geo_ku_link_margin" in bench_path.read_text(encoding="utf-8")

        lb_shot = ROOT / "docs" / "screenshots" / "link_budget_linearity.png"
        assert lb_shot.is_file()
        assert lb_shot.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"

    def test_native_installers_icons_and_release_workflow(self, tmp_path: Path) -> None:
        def _load_script(script_name: str):
            script_path = ROOT / "packaging" / script_name
            spec = importlib.util.spec_from_file_location(script_path.stem, script_path)
            assert spec is not None and spec.loader is not None
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            return mod

        build_deb = _load_script("build_deb.py")
        gen_icons = _load_script("generate_icons.py")

        icons = gen_icons.generate_icons(tmp_path / "icons")
        svg_text = (ROOT / "src" / "assets" / "icon.svg").read_text(encoding="utf-8")
        assert "<text" not in svg_text

        ico_bytes = icons["ico"].read_bytes()
        assert ico_bytes[:4] == b"\x00\x00\x01\x00"
        assert len(ico_bytes) > 1000
        # Verify 48x48 DIB entry (index 3) encodes real 1-bit transparency AND mask
        import struct

        w, _, _, _, _, _, _, off = struct.unpack_from("<BBBBHHII", ico_bytes, 6 + 3 * 16)
        size = w or 256
        stride = ((size + 31) // 32) * 4
        mask = ico_bytes[off + 40 + size * size * 4 : off + 40 + size * size * 4 + stride * size]
        assert ((mask[0] >> 7) & 1) == 1  # transparent corner
        assert ((mask[(size // 2) * stride + (size // 2) // 8] >> (7 - ((size // 2) % 8))) & 1) == 0

        from src.gui import load_app_icon

        app_icon = load_app_icon()
        assert not app_icon.isNull()
        assert not app_icon.pixmap(64, 64).isNull()

        icns_bytes = icons["icns"].read_bytes()
        assert icns_bytes[:4] == b"icns"
        assert len(icns_bytes) > 1000

        png_bytes = icons["png_256"].read_bytes()
        assert png_bytes[:8] == b"\x89PNG\r\n\x1a\n"

        dummy_dist = tmp_path / "dist_kelvinrf"
        dummy_dist.mkdir()
        (dummy_dist / "KelvinRF").write_text("#!/bin/sh\necho ok\n", encoding="utf-8")

        stage_dir = build_deb.build_deb_package(
            dist_dir=dummy_dist,
            icons_dir=tmp_path / "icons",
            stage_dir=tmp_path / "deb_stage",
            output_dir=tmp_path / "out",
            deb_version="1.1.2~git1234567",
            filename_tag="latest",
            stage_only=True,
        )
        control_text = (stage_dir / "DEBIAN" / "control").read_text(encoding="utf-8")
        assert "Package: kelvinrf" in control_text
        assert "Version: 1.1.2~git1234567" in control_text
        launcher = stage_dir / "usr" / "bin" / "kelvinrf"
        assert launcher.is_file()
        if os.name != "nt":
            assert (launcher.stat().st_mode & 0o111) != 0
        desktop = (stage_dir / "usr" / "share" / "applications" / "kelvinrf.desktop").read_text(encoding="utf-8")
        assert "Exec=/usr/bin/kelvinrf" in desktop
        assert (stage_dir / "usr" / "share" / "icons" / "hicolor" / "256x256" / "apps" / "kelvinrf.png").is_file()
        assert (stage_dir / "usr" / "share" / "icons" / "hicolor" / "scalable" / "apps" / "kelvinrf.svg").is_file()

        iss_text = (ROOT / "packaging" / "installer.iss").read_text(encoding="utf-8")
        assert "AppName=KelvinRF" in iss_text
        assert "PrivilegesRequired=lowest" in iss_text
        assert "SetupIconFile" in iss_text

        wf_text = (ROOT / ".github" / "workflows" / "ci-release.yml").read_text(encoding="utf-8")
        for expected in ("Windows-Setup", ".dmg", "build_deb.py", "tag_name: latest", "prerelease: true"):
            assert expected in wf_text
