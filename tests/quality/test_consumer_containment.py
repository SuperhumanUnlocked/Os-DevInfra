"""Consumer containment and source-independent omission-loss controls."""

from __future__ import annotations

from tests.product_reference import reference

import ast
from tests.catalog_fixture import replace
from pathlib import Path
import subprocess

import pytest

from gepetto_devinfra.quality import MemberRole, plan_development, representative_catalog
from gepetto_devinfra.quality.worlds import pytest_provider_for
from tests.quality.test_quality_planner import changeset, snapshot_entry, execution_context
from tests.quality.test_evidence_category import _Graph, _is_test

ROOT = reference().root
# Reviewed producer -> consumer relations; deliberately independent of catalog data.
RELATIONS = (('ec_bootstrap.start_decision_core',
  'Gepetto/EC/bootstrap/__main__.py',
  'Gepetto/EC/mainhost_lifecycle/operations.py',
  'Gepetto/EC/mainhost_lifecycle/tests/test_operations.py',
  'WIRING',
  'MainHost consumes the Bootstrap facts, observations, start/report or port interface; consumer decision '
  'assertions must execute.'),
 ('ec_bootstrap.start_decision_core',
  'Gepetto/EC/bootstrap/facts.py',
  'Gepetto/EC/mainhost_lifecycle/controller.py',
  'Gepetto/EC/mainhost_lifecycle/tests/test_controller.py',
  'WIRING',
  'MainHost consumes the Bootstrap facts, observations, start/report or port interface; consumer decision '
  'assertions must execute.'),
 ('ec_bootstrap.start_decision_core',
  'Gepetto/EC/bootstrap/facts.py',
  'Gepetto/EC/mainhost_lifecycle/operations.py',
  'Gepetto/EC/mainhost_lifecycle/tests/test_operations.py',
  'WIRING',
  'MainHost consumes the Bootstrap facts, observations, start/report or port interface; consumer decision '
  'assertions must execute.'),
 ('ec_bootstrap.start_decision_core',
  'Gepetto/EC/bootstrap/facts.py',
  'Gepetto/EC/mainhost_lifecycle/win_process.py',
  'Gepetto/EC/mainhost_lifecycle/tests/test_win_process.py',
  'WIRING',
  'MainHost consumes the Bootstrap facts, observations, start/report or port interface; consumer decision '
  'assertions must execute.'),
 ('ec_bootstrap.start_decision_core',
  'Gepetto/EC/bootstrap/lock.py',
  'Gepetto/EC/mainhost_lifecycle/operations.py',
  'Gepetto/EC/mainhost_lifecycle/tests/test_operations.py',
  'WIRING',
  'MainHost consumes the Bootstrap facts, observations, start/report or port interface; consumer decision '
  'assertions must execute.'),
 ('ec_bootstrap.start_decision_core',
  'Gepetto/EC/bootstrap/observations.py',
  'Gepetto/EC/mainhost_lifecycle/controller.py',
  'Gepetto/EC/mainhost_lifecycle/tests/test_controller.py',
  'WIRING',
  'MainHost consumes the Bootstrap facts, observations, start/report or port interface; consumer decision '
  'assertions must execute.'),
 ('ec_bootstrap.start_decision_core',
  'Gepetto/EC/bootstrap/observations.py',
  'Gepetto/EC/mainhost_lifecycle/operations.py',
  'Gepetto/EC/mainhost_lifecycle/tests/test_operations.py',
  'WIRING',
  'MainHost consumes the Bootstrap facts, observations, start/report or port interface; consumer decision '
  'assertions must execute.'),
 ('ec_bootstrap.start_decision_core',
  'Gepetto/EC/bootstrap/planning.py',
  'Gepetto/EC/mainhost_lifecycle/operations.py',
  'Gepetto/EC/mainhost_lifecycle/tests/test_operations.py',
  'WIRING',
  'MainHost consumes the Bootstrap facts, observations, start/report or port interface; consumer decision '
  'assertions must execute.'),
 ('ec_bootstrap.start_decision_core',
  'Gepetto/EC/bootstrap/ports.py',
  'Gepetto/EC/mainhost_lifecycle/controller.py',
  'Gepetto/EC/mainhost_lifecycle/tests/test_controller.py',
  'WIRING',
  'MainHost consumes the Bootstrap facts, observations, start/report or port interface; consumer decision '
  'assertions must execute.'),
 ('ec_bootstrap.start_decision_core',
  'Gepetto/EC/bootstrap/ports.py',
  'Gepetto/EC/mainhost_lifecycle/operations.py',
  'Gepetto/EC/mainhost_lifecycle/tests/test_operations.py',
  'WIRING',
  'MainHost consumes the Bootstrap facts, observations, start/report or port interface; consumer decision '
  'assertions must execute.'),
 ('ec_bootstrap.start_decision_core',
  'Gepetto/EC/bootstrap/ports.py',
  'Gepetto/EC/mainhost_lifecycle/win_process.py',
  'Gepetto/EC/mainhost_lifecycle/tests/test_win_process.py',
  'WIRING',
  'MainHost consumes the Bootstrap facts, observations, start/report or port interface; consumer decision '
  'assertions must execute.'),
 ('ec_bootstrap.start_decision_core',
  'Gepetto/EC/bootstrap/probes.py',
  'Gepetto/EC/mainhost_lifecycle/operations.py',
  'Gepetto/EC/mainhost_lifecycle/tests/test_operations.py',
  'WIRING',
  'MainHost consumes the Bootstrap facts, observations, start/report or port interface; consumer decision '
  'assertions must execute.'),
 ('ec_bootstrap.start_decision_core',
  'Gepetto/EC/bootstrap/report.py',
  'Gepetto/EC/mainhost_lifecycle/operations.py',
  'Gepetto/EC/mainhost_lifecycle/tests/test_operations.py',
  'WIRING',
  'MainHost consumes the Bootstrap facts, observations, start/report or port interface; consumer decision '
  'assertions must execute.'),
 ('ec_device_agents.target_launch_contract',
  'Gepetto/EC/device_agents/app/core/__init__.py',
  'Gepetto/EC/registry/generator/core.py',
  'Gepetto/EC/registry/tests/test_generator_vllm.py::TestVerifySpecs',
  'WIRING',
  'Consumer preserves the Agent spec/resolve interface, release identity, binding failure, or deploy-result '
  'vocabulary.'),
 ('ec_device_agents.target_launch_contract',
  'Gepetto/EC/device_agents/app/core/models.py',
  'Gepetto/EC/registry/generator/core.py',
  'Gepetto/EC/registry/tests/test_generator_vllm.py::TestVerifySpecs',
  'WIRING',
  'Consumer preserves the Agent spec/resolve interface, release identity, binding failure, or deploy-result '
  'vocabulary.'),
 ('ec_device_agents.target_launch_contract',
  'Gepetto/EC/device_agents/app/core/resolver.py',
  'Gepetto/EC/registry/generator/core.py',
  'Gepetto/EC/registry/tests/test_generator_vllm.py::TestVerifySpecs',
  'WIRING',
  'Consumer preserves the Agent spec/resolve interface, release identity, binding failure, or deploy-result '
  'vocabulary.'),
 ('ec_device_agents.target_launch_contract',
  'Gepetto/EC/device_agents/app/core/spec_loader.py',
  'Gepetto/EC/registry/generator/core.py',
  'Gepetto/EC/registry/tests/test_generator_vllm.py::TestVerifySpecs',
  'WIRING',
  'Consumer preserves the Agent spec/resolve interface, release identity, binding failure, or deploy-result '
  'vocabulary.'),
 ('ec_device_agents.target_launch_contract',
  'Gepetto/EC/device_agents/deploy/binding.py',
  'Gepetto/EC/profiles/__main__.py',
  'Gepetto/EC/profiles/tests/test_cli.py',
  'WIRING',
  'Consumer preserves the Agent spec/resolve interface, release identity, binding failure, or deploy-result '
  'vocabulary.'),
 ('ec_device_agents.target_launch_contract',
  'Gepetto/EC/device_agents/deploy/binding.py',
  'Gepetto/EC/profiles/reconcile.py',
  'Gepetto/EC/profiles/tests/test_cli.py',
  'WIRING',
  'Consumer preserves the Agent spec/resolve interface, release identity, binding failure, or deploy-result '
  'vocabulary.'),
 ('ec_device_agents.target_launch_contract',
  'Gepetto/EC/device_agents/deploy/manifests.py',
  'Gepetto/EC/registry/generator/core.py',
  'Gepetto/EC/registry/tests/test_generator_identity.py',
  'WIRING',
  'Consumer preserves the Agent spec/resolve interface, release identity, binding failure, or deploy-result '
  'vocabulary.'),
 ('ec_device_agents.target_launch_contract',
  'Gepetto/EC/device_agents/deploy/ops.py',
  'Gepetto/EC/profiles/reconcile.py',
  'Gepetto/EC/profiles/tests/test_contracts.py::TestVocabularyStaysInStepWithTheDeployPort',
  'WIRING',
  'Consumer preserves the Agent spec/resolve interface, release identity, binding failure, or deploy-result '
  'vocabulary.'),
 ('ec_mainhost_lifecycle.process_lifecycle_authority',
  'Gepetto/EC/mainhost_lifecycle/guard.py',
  'Gepetto/EC/bootstrap/lock.py',
  'Gepetto/EC/bootstrap/tests/test_campaign.py::TestCampaignLockLifecycle',
  'WIRING',
  'Bootstrap consumes the promoted guard or lifecycle dispatch/report; refusal, lock ownership and output '
  'projection are asserted.'),
 ('ec_mainhost_lifecycle.process_lifecycle_authority',
  'Gepetto/EC/mainhost_lifecycle/operations.py',
  'Gepetto/EC/bootstrap/__main__.py',
  'Gepetto/EC/bootstrap/tests/test_main.py',
  'WIRING',
  'Bootstrap consumes the promoted guard or lifecycle dispatch/report; refusal, lock ownership and output '
  'projection are asserted.'),
 ('ec_mainhost_lifecycle.process_lifecycle_authority',
  'Gepetto/EC/mainhost_lifecycle/report.py',
  'Gepetto/EC/bootstrap/__main__.py',
  'Gepetto/EC/bootstrap/tests/test_main.py',
  'WIRING',
  'Bootstrap consumes the promoted guard or lifecycle dispatch/report; refusal, lock ownership and output '
  'projection are asserted.'),
 ('ec_profiles.desired_release_convergence',
  'Gepetto/EC/profiles/contracts.py',
  'Gepetto/EC/registry/tooling.py',
  'Gepetto/EC/registry/tests/test_tooling_reconcile_hook.py',
  'WIRING',
  'Existing Registry writer composition and committed sync-result assertions already bind the Profiles '
  'contract.'),
 ('ec_profiles.desired_release_convergence',
  'Gepetto/EC/profiles/reconcile.py',
  'Gepetto/EC/registry/cli.py',
  'Gepetto/EC/registry/tests/test_tooling_client_fk.py',
  'WIRING',
  'Existing Registry writer composition and committed sync-result assertions already bind the Profiles '
  'contract.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/cli.py',
  'Gepetto/persistence/cli.py',
  'Gepetto/persistence/tests/test_recovery.py::TestRegistrySeedWiring',
  'WIRING',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or '
  'restore-result projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/consistency_scan.py',
  'Gepetto/persistence/cli.py',
  'Gepetto/persistence/tests/test_semantic_export_gate.py::TestBindingCompleteness',
  'WIRING',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or '
  'restore-result projection.'),
 # BL-152 AP-4 WO-4a-L2. The three rows that stood here —
 # `profiles/reconcile.py` <- `generator/{core,vllm,tensorrt}.py` — are RETIRED.
 # The reconciler named two concrete emitters to register them; the generator
 # package owns registration now, so the three edges collapsed into the single
 # package edge reviewed in BL152_RELATIONS below. Removed rather than left
 # standing: a reviewed row for an import nobody performs is a certification of
 # nothing, and `test_no_new_external_production_relation_can_hide_behind_
 # complete_true` reports it as stale.
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/models.py',
  'Gepetto/EC/router/config/runtimes_loader.py',
  'Gepetto/EC/router/tests/test_bootstrap.py',
  'WIRING',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or '
  'restore-result projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/models.py',
  'Gepetto/EC/router/dtos/ui/factory.py',
  'Gepetto/EC/router/tests/test_dto_factory.py',
  'WIRING',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or '
  'restore-result projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/models.py',
  'Gepetto/M2/flow/execution_router.py',
  'Gepetto/M2/tests/test_m2_execution_integration.py',
  'WIRING',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or '
  'restore-result projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/models.py',
  'Gepetto/M2/policy/governance_bundle.py',
  'Gepetto/M2/tests/test_governance_bundle.py',
  'WIRING',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or '
  'restore-result projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/launch_schema.py',
  'Gepetto/E3/assessment/method_v2_summary.py',
  'Gepetto/E3/assessment/tests/test_method_v2_runner.py::test_canonical_or_null_quantization_projects_unchanged',
  'WIRING',
  'Method-v2 deployable configuration consumes the existing Registry launch vocabulary and typed writer '
  'validation; the consumer proof exercises both without widening Registry ownership.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/tooling.py',
  'Gepetto/E3/assessment/method_v2_summary.py',
  'Gepetto/E3/assessment/tests/test_method_v2_runner.py::test_canonical_or_null_quantization_projects_unchanged',
  'WIRING',
  'Method-v2 deployable configuration consumes the existing Registry launch vocabulary and typed writer '
  'validation; the consumer proof exercises both without widening Registry ownership.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/ollama_desired_state_store.py',
  'Gepetto/EC/router/api/ollama.py',
  'Gepetto/EC/router/tests/test_ollama_lifecycle.py',
  'WIRING',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or '
  'restore-result projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/ollama_desired_state_store.py',
  'Gepetto/EC/router/service.py',
  'Gepetto/EC/router/tests/test_ollama_lifecycle.py',
  'WIRING',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or '
  'restore-result projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/runtime_lifecycle_store.py',
  'Gepetto/EC/router/bootstrap.py',
  'Gepetto/EC/router/tests/test_bootstrap.py',
  'WIRING',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or '
  'restore-result projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/runtime_lifecycle_store.py',
  'Gepetto/EC/router/core/runtime_manager.py',
  'Gepetto/EC/router/tests/test_control_reconciliation.py',
  'WIRING',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or '
  'restore-result projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/runtime_lifecycle_store.py',
  'Gepetto/EC/router/service.py',
  'Gepetto/EC/router/tests/test_control_reconciliation.py',
  'WIRING',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or '
  'restore-result projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/store.py',
  'Gepetto/EC/profiles/__main__.py',
  'Gepetto/EC/profiles/tests/test_cli.py',
  'WIRING',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or '
  'restore-result projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/store.py',
  'Gepetto/EC/router/api/clients.py',
  'Gepetto/EC/router/tests/test_api_clients.py',
  'WIRING',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or '
  'restore-result projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/store.py',
  'Gepetto/EC/router/api/profiles.py',
  'Gepetto/EC/router/tests/test_api_profiles.py',
  'WIRING',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or '
  'restore-result projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/store.py',
  'Gepetto/EC/router/bootstrap.py',
  'Gepetto/EC/router/tests/test_bootstrap.py',
  'WIRING',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or '
  'restore-result projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/store.py',
  'Gepetto/EC/router/config/runtimes_loader.py',
  'Gepetto/EC/router/tests/test_bootstrap.py',
  'WIRING',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or '
  'restore-result projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/store.py',
  'Gepetto/EC/router/core/runtime_manager.py',
  'Gepetto/EC/router/tests/test_control_reconciliation.py',
  'WIRING',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or '
  'restore-result projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/store.py',
  'Gepetto/EC/router/service.py',
  'Gepetto/EC/router/tests/test_control_reconciliation.py',
  'WIRING',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or '
  'restore-result projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/store.py',
  'Gepetto/M2/policy/governance_bundle.py',
  'Gepetto/M2/tests/test_governance_bundle.py',
  'WIRING',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or '
  'restore-result projection.'),
 ('ec_registry.instance_lifecycle_authority',
  'Gepetto/EC/registry/store.py',
  'Gepetto/M2/service.py',
  'Gepetto/M2/tests/test_bl077_ap2_instance_selection.py',
  'WIRING',
  'Consumer asserts Registry-backed identity, lifecycle, generated release, governance binding or '
  'restore-result projection.'),
 ('ec_profiles.desired_release_convergence',
  'Gepetto/EC/profiles/__main__.py',
  'Gepetto/EC/bootstrap/campaign.py',
  'Gepetto/EC/bootstrap/tests/test_campaign_reconcile.py::TestIsolation',
  'WIRING',
  'Explicit reconcile CLI argv and exit-code parity are asserted; the subprocess seam is not a Python import '
  'edge.'))

REQUIRED_WIRING = {'ec_bootstrap.start_decision_core': ['Gepetto/EC/mainhost_lifecycle/tests/test_controller.py',
                                      'Gepetto/EC/mainhost_lifecycle/tests/test_inventory.py',
                                      'Gepetto/EC/mainhost_lifecycle/tests/test_operations.py',
                                      'Gepetto/EC/mainhost_lifecycle/tests/test_win_process.py'],
 'ec_device_agents.target_launch_contract': ['Gepetto/EC/registry/tests/test_generator_vllm.py::TestVerifySpecs',
                                             'Gepetto/EC/registry/tests/test_generator_tensorrt.py',
                                             'Gepetto/EC/registry/tests/test_generator_identity.py',
                                             'Gepetto/EC/profiles/tests/test_cli.py',
                                             'Gepetto/EC/profiles/tests/test_contracts.py::TestVocabularyStaysInStepWithTheDeployPort',
                                             'Gepetto/EC/profiles/tests/test_reconcile.py::TestAggregation',
                                             'Gepetto/EC/router/tests/test_runtime_observation_client.py',
                                             'Gepetto/EC/router/tests/test_restart_matrix.py',
                                             'Gepetto/EC/mainhost_lifecycle/tests/test_models.py::TestBl143Parity::test_device_agent_mirror_uses_the_same_presence_values'],
 'ec_mainhost_lifecycle.process_lifecycle_authority': ['Gepetto/EC/bootstrap/tests/test_campaign.py::TestCampaignLockLifecycle',
                                                       'Gepetto/EC/bootstrap/tests/test_main.py'],
 'ec_profiles.desired_release_convergence': ['Gepetto/EC/bootstrap/tests/test_campaign_reconcile.py::TestIsolation'],
 'ec_registry.instance_lifecycle_authority': ['Gepetto/EC/profiles/tests/test_cli.py',
                                              'Gepetto/E3/assessment/tests/test_method_v2_runner.py::test_canonical_or_null_quantization_projects_unchanged',
                                              'Gepetto/EC/profiles/tests/test_provisioning.py',
                                              'Gepetto/EC/profiles/tests/test_reconcile.py',
                                              'Gepetto/EC/device_agents/tests/test_qualified_launch.py',
                                              'Gepetto/EC/router/tests/test_control_reconciliation.py',
                                              'Gepetto/EC/router/tests/test_host_shutdown.py',
                                              'Gepetto/EC/router/tests/test_ollama_lifecycle.py',
                                              'Gepetto/EC/router/tests/test_qualified_launch.py',
                                              'Gepetto/EC/router/tests/test_readiness_evaluation.py',
                                              'Gepetto/EC/router/tests/test_refresh_and_availability.py',
                                              'Gepetto/EC/router/tests/test_restart_matrix.py',
                                              'Gepetto/EC/router/tests/test_start_gate.py',
                                              'Gepetto/EC/router/tests/test_stop_resolution.py',
                                              'Gepetto/persistence/tests/test_recovery.py::TestRegistrySeedWiring',
                                              'Gepetto/persistence/tests/test_semantic_export_gate.py::TestBindingCompleteness',
                                              'Gepetto/persistence/tests/test_boot_semantic_emission.py::TestPreflightBoot']}

PRODUCER_ROOTS = {'Gepetto/EC/bootstrap/': 'ec_bootstrap.start_decision_core', 'Gepetto/EC/registry/': 'ec_registry.instance_lifecycle_authority', 'Gepetto/EC/device_agents/': 'ec_device_agents.target_launch_contract', 'Gepetto/EC/mainhost_lifecycle/': 'ec_mainhost_lifecycle.process_lifecycle_authority', 'Gepetto/EC/profiles/': 'ec_profiles.desired_release_convergence'}


EXTRA_RELATIONS = (('dev.dependency_surface_preflight',
  'Gepetto/E3/devtools/dep_surface.py',
  'Gepetto/E3/quality/catalog_devinfra.py',
  'Gepetto/E3/quality/tests/test_devinfra_catalog.py::TestDependencyContractMapping',
  'WIRING',
  'The catalog consumer must preserve the canonical dependency-trigger set and maintenance gate mapping; no '
  'dependency contract is changed.'),
 ('m2.action_vocabulary',
  'Gepetto/M2/flow/action_registry.py',
  'Gepetto/EC/file_service/access_service.py',
  'Gepetto/M2/policy/tests/test_granular_actions.py',
  'WIRING',
  'AccessService VALID_ACTIONS consumes the registry; real access decisions must reject unknown actions and '
  'retain granular outcomes.'),
 ('m2.confirmation_lifecycle',
  'Gepetto/M2/flow/confirmation_hub.py',
  'Gepetto/EC/file_service/access_service.py',
  'Gepetto/EC/file_service/tests/test_workspace_root_per_client.py::TestApplyWorkspaceRootChangeIdempotent',
  'WIRING',
  'A workspace-root change must reject only that client pending requests through the real ConfirmationHub '
  'store.'),
 ('persistence.managed_database_lifecycle',
  'Gepetto/persistence/state_root.py',
  'Gepetto/EC/device_agents/deploy/binding.py',
  'Gepetto/EC/device_agents/tests/test_binding.py::test_both_entry_points_default_to_the_state_root',
  'WIRING',
  'Both binding entry points must use the canonical state-root deployment path.'),
 ('persistence.managed_database_lifecycle',
  'Gepetto/persistence/state_root.py',
  'Gepetto/EC/profiles/reconcile.py',
  'Gepetto/EC/profiles/tests/test_reconcile.py::TestRootGuard',
  'WIRING',
  'The profile reconciler must refuse remote mutation when the production-root guard reports a non-production root.'))
RELATIONS += EXTRA_RELATIONS
# BL-160 AP-3 (F160-02): the one exact external trigger a producer root carries.
EXTERNAL_TRIGGERS = {"ec_bootstrap.start_decision_core": ("Gepetto/EC/caddy/Caddyfile",)}
TRIGGER_PINS = {'dev.dependency_surface_preflight': ('.python-version',
                                      'Gepetto/E3/assessment/.python-version',
                                      'Gepetto/E3/assessment/pyproject.toml',
                                      'Gepetto/E3/assessment/uv.lock',
                                      'Gepetto/E3/devtools/dep_surface.py',
                                      'Gepetto/E3/devtools/tests/dev_lanes_harness.py',
                                      'Gepetto/E3/devtools/tests/test_dep_surface.py',
                                      'Gepetto/E3/devtools/tests/test_dev_lanes_dependency.py',
                                      'Gepetto/E3/tests/**',
                                      'Gepetto/EC/device_agents/.python-version',
                                      'Gepetto/EC/device_agents/pyproject.toml',
                                      'Gepetto/EC/device_agents/uv.lock',
                                      'pyproject.toml',
                                      'tools/dev-lanes.core.ps1',
                                      'tools/dev-lanes.integrate.ps1',
                                      'tools/dev-lanes.lifecycle.ps1',
                                      'tools/dev-lanes.preflight.ps1',
                                      'tools/dev-lanes.ps1',
                                      'tools/dev-lanes.recover.ps1',
                                      'tools/dev-lanes.selfcheck.ps1',
                                      'tools/dev-lanes.status.ps1',
                                      'uv.lock'),
 'm2.action_vocabulary': ('Gepetto/M2/flow/action_registry.py',
                          'Gepetto/M2/flow/tests/test_action_registry.py'),
 'm2.confirmation_lifecycle': ('Gepetto/M2/flow/confirmation_hub.py',
                               'Gepetto/M2/flow/tests/test_bl084_ap3_move_flow.py',
                               'Gepetto/M2/flow/tests/test_confirmation_hub.py'),
 'persistence.managed_database_lifecycle': ('Gepetto/persistence/**',)}
REQUIRED_WIRING.update({'dev.dependency_surface_preflight': ['Gepetto/E3/quality/tests/test_devinfra_catalog.py::TestDependencyContractMapping'],
 'm2.action_vocabulary': ['Gepetto/M2/policy/tests/test_granular_actions.py'],
 'm2.confirmation_lifecycle': ['Gepetto/EC/file_service/tests/test_workspace_root_per_client.py::TestApplyWorkspaceRootChangeIdempotent'],
 'persistence.managed_database_lifecycle': ['Gepetto/EC/device_agents/tests/test_binding.py::test_both_entry_points_default_to_the_state_root',
                                            'Gepetto/EC/profiles/tests/test_reconcile.py::TestRootGuard']})


INTERNAL_RELATIONS = (('s1.workspace_root_isolation',
  'Gepetto/EC/file_service/adapters/http_deps.py',
  'Gepetto/EC/file_service/adapters/http_endpoints_fileops.py',
  'Gepetto/EC/file_service/tests/test_http_adapter.py::TestHTTPAdapter',
  'WIRING',
  'Real HTTP file-operation requests consume the service dependency.'),
 ('s1.pending_write_integrity',
  'Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py',
  'Gepetto/EC/file_service/adapters/http_adapter.py',
  'Gepetto/EC/file_service/tests/test_http_adapter.py::TestOpsReadEndpoints',
  'WIRING',
  'Mounted pending list/detail responses must preserve metadata and exclude staged payload.'),
 ('s1.workspace_path_containment',
  'Gepetto/EC/file_service/path_resolver.py',
  'Gepetto/EC/file_service/write_executor.py',
  'Gepetto/EC/file_service/tests/test_write_executor.py::test_path_resolution_failure_domain_error',
  'WIRING',
  'A traversal rejected by the resolver must reach the write executor as a domain refusal with no write.'),
 ('m2.action_vocabulary',
  'Gepetto/M2/flow/action_registry.py',
  'Gepetto/M2/flow/operation_router.py',
  'Gepetto/M2/flow/tests/test_operation_router_read.py',
  'WIRING',
  'Router action classification must dispatch the declared read actions and reject invalid input.'),
 ('m2.confirmation_lifecycle',
  'Gepetto/M2/flow/confirmation_hub.py',
  'Gepetto/M2/flow/operation_router.py',
  'Gepetto/M2/flow/tests/test_operation_router_write.py',
  'WIRING',
  'Pending writes must forward action, payload, pre-hash and expiry to the confirmation port.'),
 ('m2.result_wire_contracts',
  'Gepetto/M2/flow/operation_result.py',
  'Gepetto/M2/flow/confirmation_hub.py',
  'Gepetto/M2/flow/tests/test_confirmation_hub.py',
  'WIRING',
  'Confirmation completion and refusals must preserve the typed operation result.'),
 ('m2.result_wire_contracts',
  'Gepetto/M2/flow/operation_result.py',
  'Gepetto/M2/flow/validation_outcome.py',
  'Gepetto/M2/flow/tests/test_validation_outcome.py',
  'WIRING',
  'Validation outcomes retain status, reason and immutable detail semantics.'),
 ('m2.validation_outcome',
  'Gepetto/M2/flow/validation_outcome.py',
  'Gepetto/M2/flow/confirmation_hub.py',
  'Gepetto/M2/flow/tests/test_confirmation_hub.py',
  'WIRING',
  'The hub must preserve validation failures instead of treating them as successful execution.'))
RELATIONS += INTERNAL_RELATIONS

# BL-152 AP-4 (F152-09), PL certification 2026-09-20 + addendum. Every
# cross-capability edge the BL leaves, reviewed as the boundary it should be
# rather than as the one the concept happened to produce. Two of the original
# eight were NOT certified and are gone rather than listed here: the Router no
# longer names concrete emitters (it asks the generator PACKAGE), and the D6
# route no longer imports `device_agents.deploy.binding` (it asks one
# `EC.profiles` entry). WO-4a-L1 narrowed them; these rows certify what is left.
#
# Each selector is a consumer-side test that asserts the RELATION, not merely a
# suite that touches the consumer -- what each one proves is stated in its
# reason, and `test_losing_foreign_assertions_is_red` fails if the member that
# covers it ever stops existing.
BL152_RELATIONS = (
    ('ec_profiles.desired_release_convergence',
     'Gepetto/EC/profiles/contracts.py',
     'Gepetto/EC/registry/cli.py',
     'Gepetto/EC/registry/tests/test_reconcile_authority.py::TestHookSelection',
     'WIRING',
     'The Registry write hook reports its outcome in the reconciler vocabulary: a non-authoritative database '
     'must answer the typed ClientSyncStatus.NOT_STATE_ROOT_REGISTRY and ProfileSyncStatus.DEGRADED, not a '
     'message the writer parses.'),
    ('ec_registry.instance_lifecycle_authority',
     'Gepetto/EC/registry/store.py',
     'Gepetto/EC/profiles/reconcile.py',
     'Gepetto/EC/profiles/tests/test_reconcile_authority.py::TestReconcileAllIsBoundToTheAuthorityRule',
     'WIRING',
     'One authority check for every reconcile entry: the gate must read the Registry own '
     'store.is_state_root_registry and not a private copy -- the class patches exactly that function and '
     'proves the reconciler moves with it, generating and deploying nothing when it says no.'),
    ('ec_registry.instance_lifecycle_authority',
     'Gepetto/EC/registry/launch_schema.py',
     'Gepetto/EC/router/core/deploy_state.py',
     'Gepetto/EC/router/tests/test_deploy_state.py::TestTheStateReasonMatrix',
     'WIRING',
     'DEPLOYED/STALE is a comparison against launch_schema.profile_revision(row) and not against a second '
     'digest of the Router own: the matrix pins that the desired revision defaults to the row own computed '
     'value.'),
    ('ec_registry.instance_lifecycle_authority',
     'Gepetto/EC/registry/generator/__init__.py',
     'Gepetto/EC/router/core/runtime_manager.py',
     'Gepetto/EC/router/tests/test_deploy_gate.py::TestTheInTaskGate',
     'WIRING',
     'The start gate refuses NOT_GENERATABLE on the generator own verdict, carrying the generator own refusal '
     'code and named field; the Router asks the PACKAGE and names no emitter, so a second runtime family '
     'answers with its own verdict instead of UNSUPPORTED_RUNTIME.'),
    ('ec_registry.instance_lifecycle_authority',
     'Gepetto/EC/registry/generator/__init__.py',
     'Gepetto/EC/profiles/reconcile.py',
     'Gepetto/EC/profiles/tests/test_reconcile.py::TestRefusalBlocksTheRemoteCall',
     'WIRING',
     'A release that does not fully generate reaches no device: the reconciler decision is the generator '
     'verdict, so a REQUIRED_FIELD_NULL row stops the whole client before any remote call and reports no '
     'bundle identity.'),
    ('ec_profiles.desired_release_convergence',
     'Gepetto/EC/profiles/__init__.py',
     'Gepetto/EC/router/api/profiles.py',
     'Gepetto/EC/router/tests/test_client_deploy.py::TestTypedOutcomes',
     'WIRING',
     'D6 has no second deploy implementation: the route answers the reconciler own ProfileSyncStatus and '
     'per-leg ClientSyncStatus verbatim, through the one EC.profiles bundle entry, for every outcome class '
     'the reconciler can produce.'),
)
RELATIONS += BL152_RELATIONS

REQUIRED_WIRING.update({
    'ec_profiles.desired_release_convergence': REQUIRED_WIRING[
        'ec_profiles.desired_release_convergence'
    ] + [
        'Gepetto/EC/registry/tests/test_reconcile_authority.py::TestHookSelection',
        'Gepetto/EC/router/tests/test_client_deploy.py::TestTypedOutcomes',
    ],
    'ec_registry.instance_lifecycle_authority': REQUIRED_WIRING[
        'ec_registry.instance_lifecycle_authority'
    ] + [
        'Gepetto/EC/profiles/tests/test_reconcile_authority.py::TestReconcileAllIsBoundToTheAuthorityRule',
        'Gepetto/EC/router/tests/test_deploy_state.py::TestTheStateReasonMatrix',
        'Gepetto/EC/router/tests/test_deploy_gate.py::TestTheInTaskGate',
    ],
})
TRIGGER_PINS.update({'m2.action_vocabulary': ('Gepetto/M2/flow/action_registry.py',
                          'Gepetto/M2/flow/tests/test_action_registry.py'),
 'm2.confirmation_lifecycle': ('Gepetto/M2/flow/confirmation_hub.py',
                               'Gepetto/M2/flow/tests/test_bl084_ap3_move_flow.py',
                               'Gepetto/M2/flow/tests/test_confirmation_hub.py'),
 'm2.result_wire_contracts': ('Gepetto/M2/flow/operation_result.py',
                              'Gepetto/M2/flow/routed_results.py',
                              'Gepetto/M2/flow/tests/test_operation_result.py',
                              'Gepetto/M2/flow/tests/test_wire_renderers.py',
                              'Gepetto/M2/flow/tests/test_wire_result.py',
                              'Gepetto/M2/flow/wire_renderers.py',
                              'Gepetto/M2/flow/wire_result.py'),
 'm2.validation_outcome': ('Gepetto/M2/flow/tests/test_validation_outcome.py',
                           'Gepetto/M2/flow/validation_outcome.py'),
 # BL-147 AP-2 S1 partition (PL ruling 2026-09-23): the pin's owner moved
 # these two -- the BL-084 and governance suites were members, now triggers.
 's1.pending_write_integrity': ('Gepetto/EC/file_service/access_service.py',
                                'Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py',
                                'Gepetto/EC/file_service/pending_maintenance.py',
                                'Gepetto/EC/file_service/tests/test_bl084_ap1_dispatch_and_wire.py',
                                'Gepetto/EC/file_service/tests/test_bl084_ap1_stale_safe_edit.py',
                                'Gepetto/EC/file_service/tests/test_bl084_ap3_move.py',
                                'Gepetto/EC/file_service/tests/test_bl084_ap3_move_surface.py',
                                'Gepetto/EC/file_service/tests/test_mcp_edit.py',
                                'Gepetto/EC/file_service/tests/test_mcp_governance.py',
                                'Gepetto/EC/file_service/tests/test_write_executor.py',
                                'Gepetto/EC/file_service/write_executor.py'),
 's1.workspace_path_containment': ('Gepetto/EC/file_service/path_resolver.py',
                                   'Gepetto/EC/file_service/tests/test_bl084_ap3_move.py',
                                   'Gepetto/EC/file_service/tests/test_path_resolver.py'),
 's1.workspace_root_isolation': ('Gepetto/EC/file_service/access_service.py',
                                 'Gepetto/EC/file_service/adapters/http_deps.py',
                                 'Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py',
                                 'Gepetto/EC/file_service/tests/test_health_workspace_root.py',
                                 'Gepetto/EC/file_service/tests/test_workspace_root_per_client.py')})
REQUIRED_WIRING.update({'m2.action_vocabulary': ['Gepetto/M2/policy/tests/test_granular_actions.py',
                          'Gepetto/M2/flow/tests/test_operation_router_read.py'],
 'm2.confirmation_lifecycle': ['Gepetto/EC/file_service/tests/test_workspace_root_per_client.py::TestApplyWorkspaceRootChangeIdempotent',
                               'Gepetto/M2/flow/tests/test_operation_router_write.py'],
 'm2.result_wire_contracts': ['Gepetto/M2/flow/tests/test_confirmation_hub.py',
                              'Gepetto/M2/flow/tests/test_validation_outcome.py'],
 'm2.validation_outcome': ['Gepetto/M2/flow/tests/test_confirmation_hub.py'],
 's1.pending_write_integrity': ['Gepetto/EC/file_service/tests/test_http_adapter.py::TestOpsReadEndpoints'],
 's1.workspace_path_containment': ['Gepetto/EC/file_service/tests/test_write_executor.py::test_path_resolution_failure_domain_error'],
 's1.workspace_root_isolation': ['Gepetto/EC/file_service/tests/test_http_adapter.py::TestHTTPAdapter']})


@pytest.fixture(scope="module")
def catalog():
    return representative_catalog(execution_context())


def covers(actual, expected):
    return actual == expected or expected.startswith(actual + "::") or expected.startswith(actual + "/")


def assert_relation(catalog, family_id, producer, selector):
    plan = plan_development(changeset(catalog, snapshot_entry(producer)), catalog, product_root=reference().root)
    family = catalog.family(family_id)
    from gepetto_devinfra.quality.repository_policy import SELF_TEST_FAMILY_IDS
    if family_id in SELF_TEST_FAMILY_IDS:
        assert family_id not in plan.family_ids
        assert any(covers(member.id.partition(':')[2],selector) for member in family.members)
        return
    assert family_id in plan.family_ids
    assert any(m.role is MemberRole.WIRING and m.required and
        covers(m.id.partition(":")[2], selector) for m in family.members), (family_id, selector)
    assert any(r.family_id == family_id and covers(r.member_id.partition(":")[2], selector)
        for b in plan.batches for r in b.members), (producer, selector)


@pytest.mark.parametrize("family,producer,consumer,selector,disposition,reason", RELATIONS)
def test_every_reviewed_relation_selects_its_foreign_assertion(catalog, family, producer, consumer, selector, disposition, reason):
    assert disposition == "WIRING" and reason
    assert_relation(catalog, family, producer, selector)


def test_no_new_external_production_relation_can_hide_behind_complete_true():
    tracked = tuple(subprocess.check_output(["git", "ls-files", "*.py"], cwd=ROOT, text=True).splitlines())
    tracked = tuple(path for path in tracked if (ROOT / path).is_file())
    graph = _Graph(tracked)
    actual = set()
    for consumer, producers in graph.imports.items():
        if _is_test(consumer):
            continue
        for producer in producers:
            if _is_test(producer):
                continue
            root = next((r for r in PRODUCER_ROOTS if producer.startswith(r)), None)
            if root and not consumer.startswith(root):
                actual.add((producer, consumer))
    # The CLI invocation is separately asserted, not a static import edge.
    expected = {(p, c) for _, p, c, _, _, _ in RELATIONS
        if c != "Gepetto/EC/bootstrap/campaign.py" and p.startswith(tuple(PRODUCER_ROOTS))}
    assert actual == expected, ("unreviewed", actual - expected, "stale", expected - actual)
    from gepetto_devinfra.quality.repository_policy import DEVINFRA, maintained_location
    from tests.process_support import TOOL_ROOT
    tool_files = tuple('devinfra/' + path.relative_to(TOOL_ROOT).as_posix()
                       for path in (TOOL_ROOT / 'gepetto_devinfra').rglob('*.py'))
    tool_graph = _Graph(tool_files)
    for _, producer, consumer, _, _, _ in EXTRA_RELATIONS + INTERNAL_RELATIONS:
        producer_world, producer_path = maintained_location(producer)
        consumer_world, consumer_path = maintained_location(consumer)
        assert producer_world == consumer_world, (producer, consumer)
        if producer_world == DEVINFRA:
            assert 'devinfra/' + producer_path in tool_graph.imports['devinfra/' + consumer_path], (producer_path, consumer_path)
        else:
            assert producer in graph.imports[consumer], (producer, consumer)


@pytest.mark.parametrize("family_id,selectors", REQUIRED_WIRING.items())
def test_foreign_members_never_widen_consumer_root_triggers(catalog, family_id, selectors):
    family = catalog.family(family_id)
    root = next((r for r, fid in PRODUCER_ROOTS.items() if fid == family_id), None)
    assert family.triggers == (
        ((root + "**",) if root else TRIGGER_PINS[family_id])
        + EXTERNAL_TRIGGERS.get(family_id, ())
    )
    for selector in selectors:
        assert root is None or not selector.startswith(root)
        # BL-147 AP-1b: a caller suite under a world root carries that world's prefix.
        assert any(m.id == f"{pytest_provider_for(selector)[1]}:{selector}"
                   and m.role is MemberRole.WIRING for m in family.members)


@pytest.mark.parametrize("family,producer,consumer,selector,disposition,reason", RELATIONS)
def test_losing_foreign_assertions_is_red(catalog, family, producer, consumer, selector, disposition, reason):
    original = catalog.family(family)
    broken = replace(original, members=tuple(m for m in original.members
        if not covers(m.id.partition(":")[2], selector)))
    damaged = replace(catalog, families=tuple(broken if f.id == family else f for f in catalog.families))
    with pytest.raises(AssertionError):
        assert_relation(damaged, family, producer, selector)


def test_access_service_reaches_existing_explicit_evidence(catalog):
    plan = plan_development(changeset(catalog, snapshot_entry("Gepetto/EC/file_service/access_service.py")), catalog, product_root=reference().root)
    assert {
        "m2.worker_policy_actions", "m2.identity_binding", "s1.workspace_root_isolation",
        "s1.pending_write_integrity", "governance.session_approval_poll",
    } <= set(plan.triggered_family_ids)
    assert any(r.member_id == "pytest:Gepetto/M2/policy/tests/test_granular_actions.py"
        for b in plan.batches for r in b.members)
    assert not (ROOT / "Gepetto/EC/file_service/tests/test_access_service.py").exists()


def test_m2_service_keeps_its_foreign_consumers_and_fixture(catalog):
    plan = plan_development(changeset(catalog, snapshot_entry("Gepetto/M2/service.py")), catalog, product_root=reference().root)
    selectors = [r.member_id.removeprefix("pytest:") for b in plan.batches for r in b.members]
    for consumer in (
        "Gepetto/EC/workerbee/tests/integration/test_e2e.py",
        "Gepetto/E3/comms_harness/tests/test_comms_harness.py",
        "Gepetto/M2/tests/test_m2_execution_integration.py",
    ):
        assert any(covers(s, consumer) for s in selectors)
    # conftest is fixture support, automatically loaded by those selected M2 nodes.
    tree = ast.parse((ROOT / "Gepetto/M2/tests/conftest.py").read_text(encoding="utf-8"))
    assert not any(isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name.startswith("test_") for n in ast.walk(tree))


ORACLE_RELATIONS = (('s1.workspace_root_isolation',
  'Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py',
  'Gepetto/EC/file_service/adapters/http_adapter.py',
  'Gepetto/EC/file_service/tests/test_workspace_root_per_client.py',
  'ORACLE',
  'Existing endpoint contract assertions cover client workspace changes.'),
 ('s1.ui_dto_response_shape',
  'Gepetto/EC/file_service/dtos/ui/governance.py',
  'Gepetto/EC/file_service/access_service.py',
  'Gepetto/EC/file_service/tests/test_dtos_ui.py',
  'ORACLE',
  'Closed approval vocabulary and payload shape are tested by the dedicated schema oracle.'),
 ('s1.ui_dto_response_shape',
  'Gepetto/EC/file_service/dtos/ui/governance.py',
  'Gepetto/EC/file_service/adapters/http_endpoints_ops_clients.py',
  'Gepetto/EC/file_service/tests/test_dtos_ui_governance_responses.py',
  'ORACLE',
  'Dedicated governance response oracle covers the consumed response contract.'),
 ('s1.ui_dto_response_shape',
  'Gepetto/EC/file_service/dtos/ui/sessions.py',
  'Gepetto/EC/file_service/adapters/http_endpoints_ops_pending.py',
  'Gepetto/EC/file_service/tests/test_dtos_ui_sessions_pending_responses.py',
  'ORACLE',
  'Dedicated pending response oracle covers list/detail fields and extra-field refusal.'),
 ('s1.ui_dto_response_shape',
  'Gepetto/EC/file_service/dtos/ui/sessions.py',
  'Gepetto/EC/file_service/adapters/http_endpoints_ops_sessions.py',
  'Gepetto/EC/file_service/tests/test_dtos_ui_sessions_actions_responses.py',
  'ORACLE',
  'Dedicated sessions response oracle covers the consumed contract.'),
 ('m2.execute_dto',
  'Gepetto/M2/dtos/ui/execute.py',
  'Gepetto/M2/dtos/ui/__init__.py',
  'Gepetto/M2/tests/test_bl064_execute_contract.py',
  'ORACLE',
  'Execute contract oracle retains schema evidence; the package consumer only re-exports it.'))


@pytest.mark.parametrize("family,producer,consumer,selector,disposition,reason", ORACLE_RELATIONS)
def test_existing_dedicated_oracles_remain_selected(catalog, family, producer, consumer, selector, disposition, reason):
    assert disposition == "ORACLE" and reason
    plan = plan_development(changeset(catalog, snapshot_entry(producer)), catalog, product_root=reference().root)
    assert any(m.role is MemberRole.ORACLE and covers(m.id.removeprefix("pytest:"), selector)
        for m in catalog.family(family).members)
    assert any(r.family_id == family and covers(r.member_id.removeprefix("pytest:"), selector)
        for b in plan.batches for r in b.members)
