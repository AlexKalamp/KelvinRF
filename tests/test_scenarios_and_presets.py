"""Unit tests for Stage 2 theory solvers, presets, and JSON serialization."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest

from src.engine import (
    SCHEMA_VERSION,
    T0_KELVIN,
    CascadedStageSpec,
    analyze_topology,
    build_cascaded_stages_topology,
    get_preset,
    list_presets,
    load_topology_json,
    save_topology_json,
    solve_cascaded_stages,
    solve_lna_gain_sizing,
    solve_preamp_lossy_line,
    sweep_lna_gain_vs_snr,
    topology_from_dict,
    topology_to_dict,
    validate_topology,
)


class TestTheoryAndInverseSolvers:
    def test_scenario_1_worked_problem_1_and_topology(self) -> None:
        stages = [
            CascadedStageSpec(name="Stage 1", gain_db=10.0, noise_temp_k=1800.0),
            CascadedStageSpec(name="Stage 2", gain_db=16.0, noise_temp_k=2700.0),
            CascadedStageSpec(name="Stage 3", gain_db=20.0, noise_temp_k=4800.0),
        ]
        res = solve_cascaded_stages(stages, target_downstream_pct=10.0)
        assert res.t_comp_k == pytest.approx(2082.06, abs=0.1)
        assert res.required_g1_linear == pytest.approx(15.67, abs=0.05)
        assert res.required_g1_db == pytest.approx(11.95, abs=0.05)
        assert res.new_t_comp_k == pytest.approx(1980.0, abs=0.1)
        assert len(res.steps) >= 4

        # Verify topology built with solved G1 achieves exact 10% downstream contribution
        topo = build_cascaded_stages_topology(stages, override_g1_db=res.required_g1_db)
        analysis = analyze_topology(topo)
        assert analysis.t_comp_k == pytest.approx(1980.0, abs=0.1)
        t1 = analysis.stages[1].input_referred_temp_contribution_k
        downstream = sum(s.input_referred_temp_contribution_k for s in analysis.stages[2:])
        assert downstream == pytest.approx(0.10 * t1, rel=1e-6)

    def test_scenario_2_worked_problem_2_preamp_comparison(self) -> None:
        res = solve_preamp_lossy_line(
            lna_gain_db=20.0,
            lna_nf_db=6.0,
            line_loss_db=3.0,
            line_phys_temp_k=T0_KELVIN,
            rx_gain_db=60.0,
            rx_nf_db=16.0,
            antenna_temp_k=T0_KELVIN,
        )
        assert res.with_lna_before_line.nf_comp_db == pytest.approx(6.78, abs=0.05)
        assert res.without_lna.nf_comp_db == pytest.approx(19.00, abs=0.05)
        assert res.delta_nf_with_vs_without_db < -12.0
        assert res.delta_snr_with_vs_without_db > 10.0
        assert res.with_lna_before_line.t_sys_k < res.with_lna_after_line.t_sys_k
        assert res.delta_tsys_before_vs_after_line_k < 0.0
        assert len(res.steps) >= 4

    def test_scenario_3_worked_problem_3_lna_gain_sizing(self) -> None:
        res = solve_lna_gain_sizing(
            antenna_temp_k=150.0,
            signal_power_w=1.0e-11,
            bandwidth_hz=10.0e6,
            line_loss_db=4.0,
            line_phys_temp_k=T0_KELVIN,
            rx_gain_db=10.0,
            rx_nf_db=16.0,
            lna_nf_db=2.0,
            target_delta_snr_db=5.0,
        )
        assert res.is_feasible
        assert res.infeasibility_reason is None
        assert res.baseline.f_comp_linear == pytest.approx(100.0, rel=1e-2)
        assert res.baseline.nf_comp_db == pytest.approx(20.0, abs=0.05)
        assert res.baseline.t_sys_k == pytest.approx(28860.0, rel=1e-2)
        assert res.baseline.snr_out_db == pytest.approx(4.0, abs=0.05)

        assert res.required_lna_gain_linear == pytest.approx(3.26, abs=0.05)
        assert res.required_lna_gain_db == pytest.approx(5.13, abs=0.05)
        assert res.with_lna_analysis is not None
        assert res.with_lna_analysis.snr_out_db == pytest.approx(9.0, abs=0.05)
        assert res.with_lna_analysis.snr_out_db - res.baseline.snr_out_db == pytest.approx(
            5.0, abs=1e-6
        )

    def test_scenario_3_infeasible_targets(self) -> None:
        # Target exceeding ceiling for NF_LNA = 5 dB -> infeasible with max_allowed_lna_nf_db
        res = solve_lna_gain_sizing(
            antenna_temp_k=150.0,
            signal_power_w=1.0e-11,
            bandwidth_hz=10.0e6,
            line_loss_db=4.0,
            rx_gain_db=10.0,
            rx_nf_db=16.0,
            lna_nf_db=5.0,
            target_delta_snr_db=19.0,
        )
        assert not res.is_feasible
        assert res.infeasibility_reason is not None
        assert res.required_lna_gain_db is None
        assert res.with_lna_analysis is None
        assert res.max_allowed_lna_nf_db is not None
        assert res.max_allowed_lna_nf_db < 5.0

        # Target exceeding even ideal 0 dB NF LNA (target T_sys <= TA)
        res_absurd = solve_lna_gain_sizing(
            antenna_temp_k=150.0,
            signal_power_w=1.0e-11,
            bandwidth_hz=10.0e6,
            line_loss_db=4.0,
            rx_gain_db=10.0,
            rx_nf_db=16.0,
            lna_nf_db=2.0,
            target_delta_snr_db=30.0,
        )
        assert not res_absurd.is_feasible
        assert res_absurd.max_allowed_lna_nf_db is None

    def test_scenario_3_signed_db_and_noiseless_baseline_edge_cases(self) -> None:
        # Noisy LNA worse than baseline -> negative ceiling formatted without double sign
        res_noisy = solve_lna_gain_sizing(lna_nf_db=25.0)
        assert not res_noisy.is_feasible
        assert res_noisy.max_achievable_delta_snr_db == pytest.approx(-5.014, abs=0.01)
        assert res_noisy.infeasibility_reason is not None
        assert "+-" not in res_noisy.infeasibility_reason
        assert "-5.01 dB" in res_noisy.infeasibility_reason
        assert all("+-" not in step for step in res_noisy.steps)

        # Ideal noiseless baseline with ideal 0 dB NF LNA -> no "+inf" ceiling comparison
        res_ideal = solve_lna_gain_sizing(
            antenna_temp_k=0.0,
            line_loss_db=0.0,
            rx_nf_db=0.0,
            lna_nf_db=0.0,
        )
        assert not res_ideal.is_feasible
        assert res_ideal.max_achievable_delta_snr_db == 0.0
        assert res_ideal.infeasibility_reason is not None
        assert "+inf" not in res_ideal.infeasibility_reason
        assert "+-" not in res_ideal.infeasibility_reason
        assert "0.00 K" in res_ideal.infeasibility_reason
        assert "noiseless" in res_ideal.infeasibility_reason.lower()
        assert all("+inf" not in step for step in res_ideal.steps)

        # Ideal noiseless baseline with noisy LNA -> no math domain error
        res_ideal_noisy_lna = solve_lna_gain_sizing(
            antenna_temp_k=0.0,
            line_loss_db=0.0,
            rx_nf_db=0.0,
            lna_nf_db=2.0,
        )
        assert not res_ideal_noisy_lna.is_feasible
        assert res_ideal_noisy_lna.max_achievable_delta_snr_db == -math.inf
        assert res_ideal_noisy_lna.infeasibility_reason is not None
        assert "+-" not in res_ideal_noisy_lna.infeasibility_reason
        assert "+inf" not in res_ideal_noisy_lna.infeasibility_reason

        # Zero antenna temp + noiseless LNA with noisy baseline -> feasible with +∞ dB ceiling
        res_inf_ceiling = solve_lna_gain_sizing(
            antenna_temp_k=0.0,
            lna_nf_db=0.0,
        )
        assert res_inf_ceiling.is_feasible
        assert res_inf_ceiling.max_achievable_delta_snr_db == math.inf
        assert "+∞ dB" in res_inf_ceiling.steps[-1]
        assert "+inf" not in res_inf_ceiling.steps[-1]

    def test_sweep_lna_gain_vs_snr(self) -> None:
        sweep = sweep_lna_gain_vs_snr(
            gain_db_values=[0.0, 5.1322, 10.0, 20.0, 30.0],
        )
        assert len(sweep) == 5
        # SNR improvement must monotonically increase with LNA gain
        deltas = [row[3] for row in sweep]
        assert all(deltas[i] < deltas[i + 1] for i in range(len(deltas) - 1))
        assert sweep[1][3] == pytest.approx(5.0, abs=0.01)


class TestPresetsAndSerialization:
    def test_all_presets_load_analyze_and_validate(self) -> None:
        presets = list_presets()
        assert len(presets) == 14

        for info in presets:
            topo = get_preset(info.id)
            analysis = analyze_topology(topo)
            report = validate_topology(topo)
            assert report.can_simulate

            if info.id == "demo_faulty_lna_after_if":
                assert not report.is_valid
                assert any(i.code == "LNA_AFTER_IF" for i in report.errors)
            elif info.id == "slides_75_lna_after_cable":
                assert report.is_valid
                assert any(i.code == "LNA_AFTER_LOSSY_LINE" for i in report.warnings)
            else:
                assert report.is_valid, f"Preset {info.id} unexpectedly invalid: {report.errors}"
                assert math.isfinite(analysis.t_sys_k)

        with pytest.raises(KeyError):
            get_preset("does_not_exist")

    @pytest.mark.parametrize(
        "preset_id",
        [
            "dual_conv_with_lna",
            "textbook_problem_8_1",
            "worked_problem_1",
            "worked_problem_3",
        ],
    )
    def test_json_round_trip_preserves_analysis(
        self, preset_id: str, tmp_path: Path
    ) -> None:
        orig = get_preset(preset_id)
        orig_res = analyze_topology(orig)

        json_path = tmp_path / "subdir" / f"{preset_id}.json"
        save_topology_json(orig, json_path)
        loaded = load_topology_json(json_path)
        loaded_res = analyze_topology(loaded)

        assert loaded.name == orig.name
        assert len(loaded.blocks) == len(orig.blocks)
        assert len(loaded.connections) == len(orig.connections)
        assert loaded_res.architecture_type == orig_res.architecture_type
        assert loaded_res.t_sys_k == pytest.approx(orig_res.t_sys_k, rel=1e-12)
        assert loaded_res.nf_comp_db == pytest.approx(orig_res.nf_comp_db, rel=1e-12)
        assert loaded_res.snr_out_db == pytest.approx(orig_res.snr_out_db, rel=1e-12)
        assert loaded_res.g_over_t_db_k == pytest.approx(orig_res.g_over_t_db_k, rel=1e-12)
        assert loaded_res.final_freq_hz == pytest.approx(orig_res.final_freq_hz, rel=1e-12)

    @pytest.mark.parametrize("token", ["NaN", "Infinity", "-Infinity", "1e999", "-1e999"])
    def test_reject_non_finite_json_numbers(self, tmp_path: Path, token: str) -> None:
        payload = topology_to_dict(get_preset("single_conv_with_lna"))
        payload["blocks"][0]["noise_temp_k"] = "REPLACE_NUMBER"
        path = tmp_path / "nonfinite.json"
        path.write_text(json.dumps(payload).replace('"REPLACE_NUMBER"', token), encoding="utf-8")

        with pytest.raises(ValueError, match="Non-finite number"):
            load_topology_json(path)

    def test_serialization_validation_errors(self, tmp_path: Path) -> None:
        valid_dict = topology_to_dict(get_preset("single_conv_with_lna"))
        assert valid_dict["schema_version"] == SCHEMA_VERSION
        assert topology_from_dict(valid_dict).name == "Single Downconversion (Ku-Band, With LNA)"

        bad_version = dict(valid_dict, schema_version=99)
        with pytest.raises(ValueError, match="schema_version"):
            topology_from_dict(bad_version)

        bad_type = json.loads(json.dumps(valid_dict))
        bad_type["blocks"][0]["block_type"] = "quantum_flux"
        with pytest.raises(ValueError, match="Unknown block_type"):
            topology_from_dict(bad_type)

        missing_field = json.loads(json.dumps(valid_dict))
        del missing_field["blocks"][0]["id"]
        with pytest.raises(ValueError, match="Missing required field"):
            topology_from_dict(missing_field)

        malformed_path = tmp_path / "bad.json"
        malformed_path.write_text("{not valid json", encoding="utf-8")
        with pytest.raises(ValueError, match="Invalid JSON"):
            load_topology_json(malformed_path)
