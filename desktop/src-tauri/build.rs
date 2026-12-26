use sha2::{Digest, Sha256};

fn main() {
    let sidecar = "generated/productbrain-engine";
    println!("cargo:rerun-if-changed={sidecar}");
    let bytes = std::fs::read(sidecar).expect("Build the disposable Linux engine before packaging");
    assert!((64..=32 * 1024 * 1024).contains(&bytes.len()), "Engine size exceeds the package limits");
    println!("cargo:rustc-env=PB_PACKAGED_ENGINE_SHA256={:x}", Sha256::digest(bytes));
    let capabilities = tauri_build::AppManifest::new()
        .commands(&["inspect_launch", "first_launch_rendered", "open_workspace", "inspect_local_lifecycle", "minimize_product_window", "list_workspace_profiles", "select_workspace_profile", "create_workspace_profile", "edit_draft", "draft_focus_observed", "sample_observed", "overview_observed", "origins_observed", "investigation_observed", "material_review_probe", "material_review_observed", "workspace_nav_probe", "workspace_nav_observed", "attention_home_observed", "search_probe", "search_observed", "product_explorer_probe", "product_explorer_observed", "signature_review_fixture", "signature_review_observed", "relationship_graph_fixture", "relationship_graph_resize", "relationship_graph_observed", "fixed_comparison_probe", "fixed_comparison_compact", "fixed_comparison_observed", "opportunity_comparison_probe", "opportunity_comparison_compact", "opportunity_comparison_observed", "adaptive_catalog_probe", "adaptive_catalog_observed", "history_lens_probe", "history_lens_observed", "artifact_release_probe", "artifact_release_observed", "artifact_studio_probe", "artifact_studio_observed", "claim_conflict_fixture", "claim_conflict_observed", "review_lifecycle_fixture", "review_lifecycle_observed", "feature_detail_probe", "feature_detail_observed", "workspace_settings_probe", "workspace_settings_observed", "read_first_canvas_probe", "read_first_canvas_observed", "workspace_qualification_probe", "workspace_qualification_compact", "workspace_qualification_observed", "what_if_observed", "choose_discovery_folder", "choose_legacy_archive", "choose_historical_import", "choose_local_artifact_destination", "choose_project_skill_folder", "choose_local_backup", "choose_backup_recovery_destination", "save_unsaved_draft_copy", "quit"]);
    tauri_build::try_build(tauri_build::Attributes::new().app_manifest(capabilities))
        .expect("desktop capability validation failed");
}
