output "resource_group_name" {
  value = azurerm_resource_group.main.name
}

output "backend_url" {
  description = "Public HTTPS endpoint of the Azure Container Apps FastAPI backend"
  value       = "https://${azurerm_container_app.backend.ingress[0].fqdn}"
}

output "frontend_url" {
  description = "Public HTTPS URL of the Azure Static Web App"
  value       = "https://${azurerm_static_web_app.frontend.default_host_name}"
}

output "static_web_app_api_key" {
  description = "Deployment token for Azure Static Web Apps (used only in CI/CD)"
  value       = azurerm_static_web_app.frontend.api_key
  sensitive   = true
}

output "key_vault_name" {
  value = azurerm_key_vault.main.name
}

output "cosmos_endpoint" {
  value = azurerm_cosmosdb_account.main.endpoint
}
