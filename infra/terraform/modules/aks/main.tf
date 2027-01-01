locals {
  cluster_name = "${var.project}-${var.environment}-aks"
}

# ---------------------------------------------------------------------------
# Log Analytics workspace for AKS diagnostics
# (separate from Datadog; we only use Azure Monitor for control-plane logs)
# ---------------------------------------------------------------------------

resource "azurerm_log_analytics_workspace" "aks" {
  name                = "${local.cluster_name}-logs"
  resource_group_name = var.resource_group_name
  location            = var.location
  sku                 = "PerGB2018"
  retention_in_days   = var.log_retention_days
  tags                = var.tags
}

# ---------------------------------------------------------------------------
# AKS cluster
# ---------------------------------------------------------------------------

resource "azurerm_kubernetes_cluster" "this" {
  name                = local.cluster_name
  location            = var.location
  resource_group_name = var.resource_group_name
  dns_prefix          = local.cluster_name
  kubernetes_version  = var.kubernetes_version

  # Workload Identity (OIDC issuer + workload identity addon)
  oidc_issuer_enabled       = true
  workload_identity_enabled = true

  # Azure RBAC for Kubernetes — no local accounts.
  role_based_access_control_enabled = true
  local_account_disabled            = true

  azure_active_directory_role_based_access_control {
    azure_rbac_enabled     = true
    admin_group_object_ids = var.admin_group_object_ids
    tenant_id              = var.tenant_id
  }

  # Private cluster only in prod (per env override).
  private_cluster_enabled = var.private_cluster

  # System node pool (managed addons, CoreDNS, etc.).
  default_node_pool {
    name                = "system"
    vm_size             = var.system_vm_size
    node_count          = var.system_node_count
    vnet_subnet_id      = var.aks_nodes_subnet_id
    zones               = var.availability_zones
    os_disk_size_gb     = 100
    os_disk_type        = "Managed"
    type                = "VirtualMachineScaleSets"
    only_critical_addons_enabled = true
    upgrade_settings {
      max_surge = "33%"
    }
  }

  identity {
    type = "SystemAssigned"
  }

  # Azure CNI Overlay + Calico network policy
  network_profile {
    network_plugin      = "azure"
    network_plugin_mode = "overlay"
    network_policy      = "calico"
    pod_cidr            = var.pod_cidr
    service_cidr        = var.service_cidr
    dns_service_ip      = var.dns_service_ip
    load_balancer_sku   = "standard"
    outbound_type       = "loadBalancer"
  }

  # Diagnostic data to Log Analytics
  oms_agent {
    log_analytics_workspace_id      = azurerm_log_analytics_workspace.aks.id
    msi_auth_for_monitoring_enabled = true
  }

  key_vault_secrets_provider {
    secret_rotation_enabled  = true
    secret_rotation_interval = "5m"
  }

  microsoft_defender {
    log_analytics_workspace_id = azurerm_log_analytics_workspace.aks.id
  }

  api_server_access_profile {
    authorized_ip_ranges = var.private_cluster ? null : var.api_server_authorized_ip_ranges
  }

  auto_scaler_profile {
    expander                    = "least-waste"
    scale_down_unneeded         = "10m"
    scale_down_delay_after_add  = "5m"
    skip_nodes_with_system_pods = true
  }

  tags = var.tags
}

# ---------------------------------------------------------------------------
# User node pool (KEDA-driven autoscaling target for consumers)
# ---------------------------------------------------------------------------

resource "azurerm_kubernetes_cluster_node_pool" "user" {
  name                  = "user"
  kubernetes_cluster_id = azurerm_kubernetes_cluster.this.id
  vm_size               = var.user_vm_size
  node_count            = var.user_min_count
  min_count             = var.user_min_count
  max_count             = var.user_max_count
  auto_scaling_enabled  = true
  vnet_subnet_id        = var.aks_nodes_subnet_id
  zones                 = var.availability_zones
  os_disk_size_gb       = 200
  os_type               = "Linux"
  mode                  = "User"

  node_labels = {
    "workload" = "capital-markets"
  }

  upgrade_settings {
    max_surge = "33%"
  }

  tags = var.tags
}

# ---------------------------------------------------------------------------
# Diagnostic settings — control plane logs to Log Analytics
# ---------------------------------------------------------------------------

resource "azurerm_monitor_diagnostic_setting" "aks" {
  name                       = "${local.cluster_name}-diag"
  target_resource_id         = azurerm_kubernetes_cluster.this.id
  log_analytics_workspace_id = azurerm_log_analytics_workspace.aks.id

  enabled_log {
    category = "kube-apiserver"
  }
  enabled_log {
    category = "kube-audit"
  }
  enabled_log {
    category = "kube-audit-admin"
  }
  enabled_log {
    category = "kube-controller-manager"
  }
  enabled_log {
    category = "kube-scheduler"
  }
  enabled_log {
    category = "guard"
  }

  metric {
    category = "AllMetrics"
  }
}
