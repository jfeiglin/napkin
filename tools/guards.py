"""The tests that guard each source module (`python -m tools.check --touched`).

`GUARDS` maps a pattern of source paths to a list of tests. A pattern and a path are relative to the
root of the checkout. A pattern matches a path when it has the same number of parts and each part
matches (`fnmatch`): a `*` does not go into a subfolder. The tests of a module are the union of the
lists of all the patterns that match it, in the order of `GUARDS`. A test is a folder (with a final
`/`), a file, or a test function (`file::name`). `tests/tools/test_guards.py` makes sure that each
module of `napkin/` and `tools/` has a pattern, that each pattern matches a module, and that each test
exists.

The seed of the map: the tests whose file names name a module, and the tests that import it. The
durations of the everyday tier set the size of each list: the tests of one module take at most about
250 s of that tier, which is less than 3 min with 2 workers. The modules that almost all tests import
(`plan.py`, `run.py`, `moment.py`, `sparse.py`, the package's `__init__.py`, the program and the
compiler) get a representative subset: `ENGINE`, which runs each method of the timeline, a checkpoint
and its resume, the records and their readers and the reference engine, and then the tests of the
rules that the module makes.

When you add a module, give it a pattern. When you add a test that is the best guard of a module, add
it to the list of the module.
"""

from fnmatch import fnmatchcase
from pathlib import PurePosixPath

# A short pass through the whole engine: each method of the timeline (Lines, Family, Component,
# Sparse, DeclaredWay and MovingDeclared), a checkpoint and its resume, records and their readers,
# and the reference engine. About 50 s of the everyday tier.
ENGINE = [
    'tests/engine/test_timeline.py',
    'tests/engine/test_runtime.py',
    'tests/engine/test_runtime_events.py',
    'tests/engine/test_record.py',
    'tests/engine/test_record_restart.py',
    'tests/engine/test_routes_and_legs.py',
    'tests/engine/test_threshold_contacts.py',
    'tests/engine/test_declared_switches.py',
    'tests/engine/test_solver_memberships.py',
    'tests/engine/test_public_engine.py',
    'tests/engine/test_programs.py',
    'tests/engine/test_worked_out_values.py',
    'tests/test_session.py',
    'tests/reference/',
]

# The compiler: the model, the language and the examples.
MODEL = [
    'tests/model/',
    'tests/language/',
    'tests/acceptance/',
    'tests/test_examples.py',
    'tests/program/test_examples.py',
    'tests/commands/test_compile.py',
]

# The evidence rule and its records.
EVIDENCE = [
    'tests/evidence/',
    'tests/test_check_evidence.py',
    'tests/publish/test_owned_evidence.py',
    'tests/engine/test_artifact_evidence.py',
    'tests/engine/test_collection_evidence.py',
    'tests/engine/test_solver_evidence_branches.py',
    'tests/engine/test_port_occurrence_evidence.py',
    'tests/engine/test_flow_setting_evidence.py',
]

# Declared solvers.
SOLVERS = [
    'tests/engine/test_solvers.py',
    'tests/engine/test_random_solvers.py',
    'tests/engine/test_solver_guard.py',
    'tests/reference/test_solvers.py',
    'tests/language/test_solvers.py',
]

GUARDS = {
    # The package. Each module of its top folder is part of the public API (`tests/test_api.py`).
    'napkin/*.py': ['tests/test_api.py'],
    'napkin/__init__.py': [
        'tests/test_package.py',
        'tests/test_examples.py',
        'tests/test_session.py',
        'tests/commands/',
        'tests/engine/test_public_engine.py',
    ],
    'napkin/__main__.py': ['tests/commands/'],
    'napkin/cli.py': ['tests/commands/'],
    'napkin/commands/*.py': ['tests/commands/'],
    'napkin/distributions.py': [
        'tests/engine/test_distributions.py',
        'tests/engine/test_random_draws.py',
        'tests/engine/test_sampling.py',
        'tests/engine/test_chance.py',
        'tests/engine/test_erf.py',
    ],
    'napkin/expressions.py': [
        'tests/core/',
        'tests/model/test_expression_programs.py',
        'tests/model/test_long_expressions.py',
        'tests/model/test_shared_formulas.py',
        'tests/engine/test_radau.py',
        'tests/engine/test_erf.py',
        'tests/engine/test_chance.py',
        'tests/engine/test_lazy_reads.py',
    ],
    'napkin/package.py': [
        'tests/test_package.py',
        'tests/test_nested_packages.py',
        'tests/test_locator.py',
        'tests/language/test_packages.py',
    ],
    'napkin/paths.py': [
        'tests/test_paths.py',
        'tests/test_examples.py',
        'tests/acceptance/test_rules_across_paths.py',
        'tests/commands/test_new.py',
    ],
    'napkin/session.py': [
        'tests/test_session.py',
        'tests/test_restored_edit_stops.py',
        'tests/test_store.py',
        'tests/commands/test_play.py',
        'tests/acceptance/test_rules_across_paths.py',
        'tests/engine/test_keyed_records.py',
        'tests/engine/test_named_values.py',
        'tests/engine/test_budget_rule.py',
    ],
    'napkin/spread.py': [
        'tests/test_spread.py',
        'tests/test_paired_spreads.py',
        'tests/publish/test_brief_spreads.py',
        'scenarios/water_controls_wipe/tests/test_dc_spread.py',
        'scenarios/iv_fluid_shortage/tests/test_supply_recovery.py',
    ],
    'napkin/store.py': [
        'tests/test_store.py',
        'tests/test_result_cache.py',
        'tests/test_session.py',
        'tests/test_spread.py',
        'tests/publish/test_identity.py',
        'tests/acceptance/test_rules_across_paths.py',
        'tests/language/test_collections.py',
        'tests/engine/test_key.py',
        'tests/engine/test_full_stores.py',
        'tests/engine/test_public_engine.py',
        'tests/engine/test_named_values.py',
        'tests/engine/test_frozen_occurrences.py',
        'tests/engine/test_budget_rule.py',
    ],
    'napkin/schema/*.py': [
        'tests/evidence/test_library_integrity.py',
        'tests/evidence/test_evidence_tools.py',
        'tests/engine/test_release.py',
    ],
    # The core: expressions, units, intervals and their evaluation.
    'napkin/core/*.py': [
        'tests/core/',
        'tests/engine/test_comparison_bands.py',
        'tests/engine/test_canonical_range_endpoints.py',
        'tests/engine/test_message_units.py',
        'tests/engine/test_formula_failures.py',
        'tests/engine/test_near_ties.py',
        'tests/language/test_folded_comparisons.py',
        'tests/model/test_units.py',
        'tests/model/test_expression_programs.py',
        *ENGINE,
    ],
    'napkin/core/comparisons.py': ['tests/test_brief_comparisons.py'],
    # The one walk driver: the engine reaches it through continuous/walk.py.
    'napkin/core/fold.py': [
        'tests/engine/test_deep_graphs.py',
        'tests/engine/test_deep_engine_paths.py',
    ],
    'napkin/core/expr.py': [
        'tests/model/test_long_expressions.py',
        'tests/engine/test_rate_guard.py',
        'tests/engine/test_radau.py',
        'tests/engine/test_ledger_roundoff.py',
    ],
    'napkin/core/units.py': [
        'tests/test_catalogue_units.py',
        'tests/engine/test_program_units.py',
        'tests/engine/test_accepted_transfers.py',
    ],
    # The pictures.
    'napkin/draw/*.py': [
        'tests/draw/',
        'tests/commands/test_draw.py',
        'tests/program/test_draw_input_support.py',
    ],
    'napkin/dynamics/*.py': ['tests/dynamics/', 'tests/model/test_continuation.py'],
    # The compiler.
    'napkin/model/*.py': MODEL,
    'napkin/model/language/*.py': [*MODEL, 'scenarios/tests/test_scenario_files.py'],
    'napkin/model/evidence.py': [*EVIDENCE, 'scenarios/tests/test_assumption_review.py'],
    'napkin/model/identity.py': ['tests/publish/test_identity.py', 'tests/test_nested_packages.py'],
    'napkin/model/language/evidence.py': [*EVIDENCE, 'scenarios/tests/test_assumption_review.py'],
    'napkin/model/library.py': [*EVIDENCE, 'scenarios/tests/test_library_integrity.py'],
    'napkin/model/load.py': ['tests/evidence/test_evidence_tools.py'],
    'napkin/model/solvers.py': SOLVERS,
    'napkin/model/support.py': EVIDENCE,
    'napkin/model/views.py': [
        'tests/test_api.py',
        'tests/draw/test_model_map.py',
        'tests/draw/test_svg.py',
        'tests/draw/test_notation.py',
        'tests/draw/test_typeset.py',
        'tests/draw/test_references.py',
    ],
    # The program: what the compiler gives the engine, and the records and checkpoints of its runs.
    'napkin/program/*.py': [
        'tests/program/',
        'tests/engine/test_program_units.py',
        'tests/engine/test_published_answers.py',
        'tests/engine/test_checkpoints.py',
        'tests/engine/test_key.py',
        'tests/test_store.py',
        'tests/publish/test_identity.py',
        'tests/model/test_compiled_artifact.py',
        'tests/language/test_collections.py',
        'tests/language/test_events.py',
        'tests/language/test_solvers.py',
        *ENGINE,
    ],
    'napkin/program/artifact.py': [
        'tests/commands/test_run_report.py',
        'tests/engine/test_occurrences.py',
        'tests/engine/test_frozen_occurrences.py',
        'tests/engine/test_artifact_evidence.py',
        'tests/engine/test_selected_stage_writes.py',
        'tests/engine/test_historical_occurrence_reports.py',
        'tests/engine/test_elapsed_recording.py',
        'tests/engine/test_argument_citations.py',
        'tests/engine/test_stock_membership.py',
    ],
    'napkin/program/canonical.py': [
        'tests/engine/test_collections.py',
        'tests/engine/test_canonical_range_endpoints.py',
        'tests/language/test_packages.py',
    ],
    'napkin/program/check.py': [
        'tests/engine/test_firing_values.py',
        'tests/language/test_event_local_settings.py',
        'tests/model/test_structure_checks.py',
    ],
    'napkin/program/checkpoint.py': ['tests/test_restored_edit_stops.py', 'tests/engine/test_edits.py'],
    'napkin/program/config.py': ['tests/architecture/test_numerics.py', 'tests/test_api.py'],
    'napkin/program/record.py': [
        'tests/engine/test_record_claims.py',
        'tests/engine/test_reader_history.py',
        'tests/engine/test_keyed_records.py',
    ],
    'napkin/program/refs.py': ['tests/model/test_deep_chains.py'],
    # The engine: its studies, reports and estimators.
    'napkin/engine/*.py': ENGINE,
    'napkin/engine/allocation.py': [
        'tests/engine/test_allocation_bound_band.py',
        'tests/engine/test_valve_allocation.py',
        'tests/engine/test_bound_balance.py',
        'tests/engine/test_dense_bounds.py',
    ],
    'napkin/engine/departure.py': [
        'tests/engine/test_stock_departure_rule.py',
        'tests/engine/test_audit_switch_departure.py',
        'tests/engine/test_contact_departures.py',
        'tests/engine/test_bound_release.py',
        'tests/engine/test_departure_once.py',
    ],
    'napkin/engine/digest.py': [
        'tests/test_store.py',
        'tests/test_api.py',
        'tests/publish/test_identity.py',
        'tests/engine/test_key.py',
        'tests/engine/test_checkpoints.py',
        'tests/tools/test_verify.py',
    ],
    'napkin/engine/failures.py': [
        'tests/architecture/test_failures.py',
        'tests/engine/test_refusals.py',
        'tests/engine/test_sharing_plan.py',
        'tests/engine/test_program_units.py',
        'tests/engine/test_published_answers.py',
        'tests/engine/test_chance.py',
        'tests/engine/test_affine_switch_contact.py',
        'tests/engine/test_bound_release.py',
        'tests/engine/test_sparse_prefix.py',
        'tests/engine/test_located_endpoint_bounds.py',
        'tests/engine/test_formula_failures.py',
    ],
    'napkin/engine/estimators.py': ['tests/engine/test_estimators.py'],
    'napkin/engine/expectations.py': ['tests/engine/test_expectations.py'],
    # The tolerances of the engine: the guard of their home and the tests that read them by name.
    'napkin/engine/numerics.py': [
        'tests/architecture/test_numerics.py',
        'tests/engine/solve/',
        'tests/engine/test_radau.py',
        'tests/engine/test_chattering.py',
        'tests/engine/test_methods.py',
        'tests/engine/test_sampling.py',
        'tests/engine/test_published_answers.py',
        'tests/engine/test_program_units.py',
        'tests/reference/test_switch_band.py',
        'tests/commands/test_contract.py',
    ],
    'napkin/engine/report.py': [
        'tests/commands/test_run_report.py',
        'tests/acceptance/test_rules_across_paths.py',
        'tests/language/test_collections.py',
        'tests/language/test_membership.py',
        'tests/evidence/test_index.py',
        'tests/evidence/test_evidence_report.py',
        'tests/evidence/test_assumption_disclosure.py',
        'tests/model/test_pages.py',
        'tests/engine/test_report.py',
        'tests/engine/test_report_chains.py',
        'tests/engine/test_report_path_selection.py',
        'tests/engine/test_trail_order.py',
        'tests/engine/test_named_values.py',
        'tests/engine/test_named_collection_reports.py',
        'tests/engine/test_record_claims.py',
        'tests/engine/test_edits.py',
        'tests/engine/test_grouped_contacts.py',
        'tests/engine/test_audit_named_values.py',
        'tests/engine/test_historical_occurrence_reports.py',
        'tests/engine/test_argument_citations.py',
        'tests/engine/test_near_tie_kinds.py',
        'tests/audit/test_report_cost.py',
    ],
    'napkin/engine/sampling.py': [
        'tests/test_spread.py',
        'tests/test_paired_spreads.py',
        'tests/engine/test_sampling.py',
        'tests/engine/test_monte_carlo_study.py',
        'tests/engine/test_study_recording_request.py',
        'scenarios/water_controls_wipe/tests/test_dc_spread.py',
    ],
    'napkin/engine/solvers.py': [
        'tests/engine/test_radau_helpers.py',
        'tests/engine/test_radau.py',
        'tests/engine/test_rate_guard.py',
        'tests/engine/test_solver_guard.py',
    ],
    'napkin/engine/study.py': [
        'tests/test_spread.py',
        'tests/publish/test_identity.py',
        'tests/engine/test_monte_carlo_study.py',
        'tests/engine/test_study_recording_request.py',
        'scenarios/cyber_learning_loop/tests/test_loops.py',
        'scenarios/cyber_learning_loop/tests/test_rest_points.py',
    ],
    'napkin/engine/uncertainty.py': [
        'tests/test_spread.py',
        'tests/test_paired_spreads.py',
        'tests/engine/test_sampling.py',
        'tests/engine/test_monte_carlo_study.py',
        'tests/engine/test_history_work.py',
    ],
    # The continuous engine: the integrator, its segments, bounds and transfers.
    'napkin/engine/continuous/*.py': [
        'tests/engine/test_radau.py',
        'tests/engine/test_cumulative_integration.py',
        'tests/engine/test_closed_form_short.py',
        'tests/engine/test_closed_form_legs.py',
        'tests/engine/test_switch_segments.py',
        'tests/engine/test_switch_at_segment_start.py',
        'tests/engine/test_switching_surfaces.py',
        'tests/engine/test_affine_switch_contact.py',
        'tests/engine/test_coupled_queue_boundaries.py',
        'tests/engine/test_continuous_domains.py',
        'tests/engine/test_chattering.py',
        'tests/engine/test_dense_bounds.py',
        *ENGINE,
    ],
    'napkin/engine/continuous/__init__.py': [
        'tests/engine/test_program_units.py',
        'tests/engine/test_turning_values.py',
        'tests/engine/test_rate_guard.py',
        'tests/engine/test_moving_placement_capacity.py',
        'tests/engine/test_full_local_claims.py',
        'tests/engine/test_departure_once.py',
    ],
    'napkin/engine/continuous/bounds.py': [
        'tests/engine/test_moving_solver_bounds.py',
        'tests/engine/test_simultaneous_stock_bounds.py',
        'tests/engine/test_timeline_bounds.py',
        'tests/engine/test_located_endpoint_bounds.py',
    ],
    'napkin/engine/continuous/dense.py': [
        'tests/engine/test_turning_values.py',
        'tests/engine/test_moving_placement_capacity.py',
    ],
    'napkin/engine/continuous/fields.py': ['tests/engine/test_pulse_methods.py'],
    'napkin/engine/continuous/integrate.py': ['tests/engine/test_resolution.py'],
    'napkin/engine/continuous/kernels.py': [
        'tests/engine/test_timeline_long_steps.py',
        'tests/engine/test_turning_values.py',
    ],
    'napkin/engine/continuous/rate_guard.py': ['tests/engine/test_rate_guard.py'],
    'napkin/engine/continuous/transfers.py': [
        'tests/engine/test_rate_guard.py',
        'tests/engine/test_accepted_transfers.py',
        'tests/engine/test_contact_transfers.py',
        'tests/engine/test_sparse_prefix.py',
    ],
    'napkin/engine/continuous/walk.py': [
        'tests/engine/test_deep_graphs.py',
        'tests/engine/test_deep_engine_paths.py',
    ],
    # The declared solvers.
    'napkin/engine/solve/*.py': [
        'tests/engine/solve/',
        *SOLVERS,
        'tests/reference/test_solver_memberships.py',
        'tests/engine/test_highs.py',
        # Local sharing solves a part that no closed form answers here (`network.Instant._general`).
        'tests/engine/test_sharing_plan.py',
        'tests/engine/test_local_sharing.py',
        'tests/engine/test_local_sharing_rule.py',
        'tests/engine/test_full_local_claims.py',
        'tests/engine/test_published_answers.py',
        'tests/engine/test_program_units.py',
        'tests/engine/test_audit_inventory.py',
        *ENGINE,
    ],
    'napkin/engine/solve/__init__.py': ['tests/engine/test_moving_solver_bounds.py'],
    'napkin/engine/solve/distance.py': ['tests/engine/test_contact_group_distance.py'],
    'napkin/engine/solve/failures.py': ['tests/engine/test_formula_failures.py'],
    'napkin/engine/solve/solver.py': ['tests/engine/test_moving_solver_bounds.py'],
    # The timeline. `ENGINE` runs every method; each module adds the tests of its own rules.
    'napkin/engine/timeline/*.py': ENGINE,
    'napkin/engine/timeline/__init__.py': [
        'tests/engine/test_checkpoints.py',
        'tests/engine/test_published_answers.py',
        'tests/engine/test_solvers.py',
        'tests/engine/test_collections.py',
        'tests/engine/test_record_claims.py',
        'tests/engine/test_edits.py',
        'tests/engine/test_late_recording.py',
        'tests/engine/test_setup_stops.py',
        'tests/engine/test_clock.py',
        'tests/engine/test_named_collections.py',
    ],
    'napkin/engine/timeline/chance.py': [
        'tests/engine/test_chance.py',
        'tests/engine/test_bounded_moments.py',
        'tests/engine/test_timeline_outcomes.py',
        'tests/language/test_chance_and_actors.py',
    ],
    'napkin/engine/timeline/checkpoints.py': [
        'tests/engine/test_checkpoints.py',
        'tests/engine/test_setup_stops.py',
        'tests/engine/test_edits.py',
        'tests/engine/test_key.py',
        'tests/test_restored_edit_stops.py',
        'tests/test_store.py',
    ],
    'napkin/engine/timeline/collections.py': [
        'tests/engine/test_history_work.py',
        'tests/engine/test_collections.py',
        'tests/engine/test_named_collections.py',
        'tests/engine/test_named_collection_reports.py',
        'tests/engine/test_lazy_reads.py',
        'tests/language/test_collections.py',
    ],
    'napkin/engine/timeline/component.py': [
        'tests/engine/test_frozen_numerical_prefix.py',
        'tests/engine/test_frozen_mixed_integrals.py',
        'tests/engine/test_frozen_gross_prefix.py',
        'tests/engine/test_turning_values.py',
        'tests/engine/test_closed_form_short.py',
        'tests/engine/test_accepted_transfers.py',
        'tests/engine/test_allocated_leg_amounts.py',
        'tests/engine/test_moving_method_cutoffs.py',
        'tests/engine/test_valve_allocation.py',
        'tests/engine/test_contact_transfers.py',
        'tests/engine/test_refund_prefix.py',
        'tests/engine/test_departure_once.py',
    ],
    'napkin/engine/timeline/contacts.py': [
        'tests/engine/test_grouped_contacts.py',
        'tests/engine/test_clock_stock_contacts.py',
        'tests/engine/test_inactive_guard_contacts.py',
        'tests/engine/test_contact_batch.py',
        'tests/engine/test_band_contacts.py',
        'tests/engine/test_contact_departures.py',
        'tests/engine/test_contact_group_distance.py',
        'tests/engine/test_moving_key_contact.py',
    ],
    'napkin/engine/timeline/declared.py': [
        *SOLVERS,
        'tests/engine/test_declared_builder.py',
        'tests/engine/solve/test_ranks.py',
        'tests/engine/test_moving_solver_bounds.py',
        'tests/engine/test_frozen_numerical_prefix.py',
        'tests/engine/test_rate_guard.py',
        'tests/engine/test_published_answers.py',
        'tests/engine/test_held_branches.py',
        'tests/engine/test_stock_departure_rule.py',
        'tests/engine/test_declared_stock_faces.py',
        'tests/engine/test_allocated_leg_amounts.py',
        'tests/engine/test_moving_method_cutoffs.py',
        'tests/engine/test_valve_allocation.py',
        'tests/engine/test_contact_transfers.py',
    ],
    'napkin/engine/timeline/family.py': [
        'tests/commands/test_run.py',
        'tests/engine/test_firing_values.py',
        'tests/engine/test_timeline_bounds.py',
        'tests/engine/test_selected_stage_writes.py',
        'tests/engine/test_accepted_transfers.py',
        'tests/engine/test_held_history_budgets.py',
        'tests/engine/test_lazy_stock_posting.py',
        'tests/engine/test_contact_transfers.py',
        'tests/engine/test_chance.py',
    ],
    # The problem of a declared solver, which every run of declared.py forms.
    'napkin/engine/timeline/former.py': [
        *SOLVERS,
        'tests/engine/solve/test_ranks.py',
        'tests/engine/test_moving_solver_bounds.py',
        'tests/engine/test_frozen_numerical_prefix.py',
        'tests/engine/test_rate_guard.py',
        'tests/engine/test_published_answers.py',
        'tests/engine/test_held_branches.py',
        'tests/engine/test_stock_departure_rule.py',
        'tests/engine/test_declared_stock_faces.py',
        'tests/engine/test_allocated_leg_amounts.py',
        'tests/engine/test_moving_method_cutoffs.py',
        'tests/engine/test_valve_allocation.py',
        'tests/engine/test_contact_transfers.py',
        'tests/engine/test_claim_order.py',
    ],
    'napkin/engine/timeline/lines.py': [
        'tests/engine/test_local_sharing.py',
        'tests/engine/test_frozen_numerical_prefix.py',
        'tests/engine/test_frozen_mixed_integrals.py',
        'tests/engine/test_frozen_gross_prefix.py',
        'tests/engine/test_accepted_transfers.py',
        'tests/engine/test_round_rate_reads.py',
        'tests/engine/test_allocated_leg_amounts.py',
        'tests/engine/test_held_history_budgets.py',
        'tests/engine/test_lazy_stock_posting.py',
        'tests/engine/test_contact_transfers.py',
        'tests/engine/test_priority_at_a_face.py',
    ],
    'napkin/engine/timeline/moment.py': [
        'tests/engine/test_clock_moments.py',
        'tests/engine/test_stale_rates.py',
        'tests/engine/test_round_rate_reads.py',
        'tests/engine/test_bounded_moments.py',
        'tests/engine/test_solver_guard.py',
        'tests/engine/test_stock_step_observation.py',
        'tests/engine/test_firing_values.py',
        'tests/engine/test_clock.py',
    ],
    'napkin/engine/timeline/network.py': [
        'tests/engine/test_sharing_plan.py',
        'tests/engine/test_local_sharing.py',
        'tests/engine/test_local_sharing_rule.py',
        'tests/engine/test_closed_form_legs.py',
        'tests/engine/test_bound_release.py',
        'tests/engine/test_rationing.py',
        'tests/engine/test_priority_at_a_face.py',
    ],
    'napkin/engine/timeline/occurrences.py': [
        'tests/engine/test_occurrences.py',
        'tests/engine/test_frozen_occurrences.py',
        'tests/engine/test_historical_occurrence_reports.py',
        'tests/engine/test_port_occurrence_evidence.py',
        'tests/engine/test_selected_stage_writes.py',
    ],
    'napkin/engine/timeline/plan.py': [
        'tests/engine/test_methods.py',
        'tests/engine/test_refusals.py',
        'tests/engine/test_sharing_plan.py',
        'tests/engine/test_deep_engine_paths.py',
        'tests/engine/test_checkpoints.py',
        'tests/engine/test_turning_values.py',
        'tests/engine/test_named_values.py',
        'tests/engine/test_horizon_reads.py',
        'tests/engine/test_accepted_transfers.py',
        'tests/engine/test_ledger_roundoff.py',
        'tests/engine/test_vanishing_requests.py',
        'tests/engine/test_allocated_leg_amounts.py',
        'tests/engine/test_valve_allocation.py',
        'tests/engine/test_frozen_gross_prefix.py',
        'tests/engine/test_stock_step_observation.py',
        'tests/engine/test_stock_posting_boundaries.py',
        'tests/engine/test_sparse_prefix.py',
        'tests/engine/test_refund_prefix.py',
        'tests/engine/test_references_and_keys.py',
        'tests/engine/test_definitions.py',
        'tests/engine/test_cross_rate_dependencies.py',
        'tests/engine/test_rate_scope.py',
        'tests/engine/test_coupled_queue_boundaries.py',
    ],
    'napkin/engine/timeline/pools.py': [
        'tests/engine/test_collections.py',
        'tests/engine/test_named_collections.py',
        'tests/engine/test_filter_membership.py',
        'tests/engine/test_keyed_filter_membership.py',
        'tests/engine/test_membership_conditions.py',
        'tests/engine/test_stock_membership.py',
        'tests/language/test_membership.py',
    ],
    'napkin/engine/timeline/rate_scope.py': [
        'tests/engine/test_rate_guard.py',
        'tests/engine/test_rate_scope.py',
    ],
    'napkin/engine/timeline/reads.py': [
        'tests/engine/test_watched_reads.py',
        'tests/engine/test_horizon_reads.py',
        'tests/engine/test_round_rate_reads.py',
        'tests/engine/test_moving_reads.py',
        'tests/engine/test_lazy_reads.py',
    ],
    'napkin/engine/timeline/record.py': [
        'tests/test_record_publication.py',
        'tests/test_catalogue_records.py',
        'tests/engine/test_budget_rule.py',
        'tests/engine/test_history_work.py',
        'tests/engine/test_named_values.py',
        'tests/engine/test_record_claims.py',
        'tests/engine/test_audit_inventory.py',
        'tests/engine/test_late_recording.py',
        'tests/engine/test_keyed_records.py',
        'tests/engine/test_record_flow_and_finish.py',
        'tests/engine/test_held_history_budgets.py',
        'tests/engine/test_moving_reads.py',
        'tests/engine/test_record_postings.py',
        'tests/engine/test_reader_history.py',
        'tests/engine/test_elapsed_recording.py',
        'tests/engine/test_formula_observation.py',
        'tests/engine/test_budget_observation.py',
        'tests/engine/test_lag_bends.py',
        'tests/engine/test_closed_history_producers.py',
        'tests/engine/test_reduction_scales.py',
        'tests/engine/test_port_read_sets.py',
    ],
    'napkin/engine/timeline/region.py': [
        'tests/engine/test_held_branches.py',
        'tests/engine/test_held_branch_velocity.py',
        'tests/engine/test_switching_surfaces.py',
        'tests/engine/test_keyed_records.py',
    ],
    'napkin/engine/timeline/run.py': [
        'tests/engine/test_refusals.py',
        'tests/commands/test_run.py',
        'tests/commands/test_run_report.py',
        'tests/engine/test_checkpoints.py',
        'tests/engine/test_solvers.py',
        'tests/engine/test_trail_order.py',
        'tests/engine/test_deep_graphs.py',
        'tests/engine/test_named_values.py',
        'tests/engine/test_frozen_occurrences.py',
        'tests/engine/test_record_claims.py',
        'tests/engine/test_monte_carlo_study.py',
        'tests/engine/test_late_recording.py',
        'tests/engine/test_edits.py',
        'tests/engine/test_vanishing_requests.py',
        'tests/engine/test_keyed_records.py',
        'tests/engine/test_named_collections.py',
        'tests/engine/test_setup_stops.py',
        'tests/engine/test_record_flow_and_finish.py',
        'tests/engine/test_clock.py',
        'tests/engine/test_bounded_moments.py',
        'tests/engine/test_references_and_keys.py',
        'tests/engine/test_membership_conditions.py',
    ],
    'napkin/engine/timeline/saved.py': [
        'tests/engine/test_checkpoints.py',
        'tests/engine/test_edits.py',
        'tests/engine/test_setup_stops.py',
        'tests/engine/test_held_history_budgets.py',
        'tests/engine/test_stock_step_observation.py',
        'tests/test_restored_edit_stops.py',
    ],
    'napkin/engine/timeline/sparse.py': [
        'tests/engine/test_pulse_methods.py',
        'tests/engine/test_frozen_numerical_prefix.py',
        'tests/engine/test_frozen_mixed_integrals.py',
        'tests/engine/test_frozen_gross_prefix.py',
        'tests/engine/test_resolution.py',
        'tests/engine/test_watched_reads.py',
        'tests/engine/test_turning_values.py',
        'tests/engine/test_accepted_transfers.py',
        'tests/engine/test_switch_segments.py',
        'tests/engine/test_allocated_leg_amounts.py',
        'tests/engine/test_moving_method_cutoffs.py',
        'tests/engine/test_valve_allocation.py',
        'tests/engine/test_solver_guard.py',
        'tests/engine/test_contact_transfers.py',
        'tests/engine/test_comparison_bands.py',
        'tests/engine/test_sparse_prefix.py',
        'tests/engine/test_refund_prefix.py',
        'tests/engine/test_departure_once.py',
        'tests/engine/test_chattering.py',
        'tests/engine/test_sparse_schedule.py',
        'tests/engine/test_sparse_rate_snapshots.py',
    ],
    'napkin/engine/timeline/stocks.py': [
        'tests/engine/test_port_invariance.py',
        'tests/engine/test_resting_stock_incidence.py',
        'tests/engine/test_moving_placement_capacity.py',
        'tests/engine/test_held_branches.py',
        'tests/engine/test_ledger_roundoff.py',
        'tests/engine/test_lazy_stock_posting.py',
        'tests/engine/test_stock_posting_boundaries.py',
        'tests/engine/test_finite_stock_boundaries.py',
        'tests/engine/test_exact_stock_elapsed.py',
        'tests/engine/test_whole_stock_identity.py',
    ],
    'napkin/engine/timeline/trees.py': ['tests/engine/test_timeline_trees.py'],
    'napkin/engine/timeline/triggers.py': [
        'tests/engine/test_watched_reads.py',
        'tests/engine/test_turning_values.py',
        'tests/engine/test_ledger_roundoff.py',
        'tests/engine/test_firing_values.py',
        'tests/engine/test_trigger_classes.py',
        'tests/engine/test_solver_guard.py',
        'tests/engine/test_rearm.py',
    ],
    'napkin/engine/timeline/way.py': [
        'tests/engine/test_lazy_stock_posting.py',
        'tests/engine/test_contact_batch.py',
        'tests/engine/test_horizon_reads.py',
        'tests/engine/test_round_rate_reads.py',
    ],
    'napkin/engine/timeline/ways.py': [
        'tests/engine/test_methods.py',
        'tests/engine/test_clock_moments.py',
        'tests/engine/test_switch_segments.py',
        'tests/engine/test_solver_guard.py',
        'tests/engine/test_moving_method_cutoffs.py',
        'tests/engine/test_horizon_reads.py',
        'tests/engine/test_round_rate_reads.py',
    ],
    # The tools.
    'tools/__init__.py': ['tests/test_check.py'],
    'tools/bench/*.py': ['tests/test_bench.py', 'tests/tools/test_port_benchmark.py'],
    'tools/bench/port/*/*.py': ['tests/test_bench.py', 'tests/tools/test_port_benchmark.py'],
    'tools/catalogue.py': [
        'tests/test_check.py',
        'tests/test_scenario_ownership.py',
        'tests/test_scenario_scope.py',
        'tests/test_selection.py',
    ],
    'tools/check.py': ['tests/test_check.py'],
    'tools/evidence/*.py': ['tests/evidence/'],
    'tools/guards.py': ['tests/tools/test_guards.py', 'tests/test_check.py'],
    'tools/new.py': ['tests/test_tools_new.py', 'tests/test_tools_new_catalogue.py'],
    'tools/publish/*.py': [
        'tests/publish/',
        'tests/test_brief_comparisons.py',
        'tests/test_record_publication.py',
        'tests/test_paired_spreads.py',
    ],
    'tools/verify.py': ['tests/tools/test_verify.py', 'tests/tools/test_verify_readings.py'],
}


def covers(pattern, path):
    """True when `pattern` matches the whole of `path`, part by part (each `*` in one part)."""
    patterns, parts = PurePosixPath(pattern).parts, PurePosixPath(path).parts
    return len(patterns) == len(parts) and all(map(fnmatchcase, parts, patterns))


def patterns_of(path):
    """The patterns of `GUARDS` that match `path`."""
    return [pattern for pattern in GUARDS if covers(pattern, path)]


def _inside(test, other):
    """True when the test `other` already runs all of `test`: a folder that holds it, or a file that
    holds its function."""
    if other.endswith('/'):
        return test != other and test.startswith(other)
    return test.startswith(f'{other}::')


def distinct(tests):
    """`tests` in their order, each once, without a test that another of them holds (a file in a
    folder of the list, or a function of a file of the list)."""
    found = dict.fromkeys(tests)
    return [test for test in found if not any(_inside(test, other) for other in found)]


def guarding(paths):
    """The tests that guard `paths`, in the order of `GUARDS` (`distinct`)."""
    return distinct(
        test
        for pattern, tests in GUARDS.items()
        if any(covers(pattern, path) for path in paths)
        for test in tests
    )
