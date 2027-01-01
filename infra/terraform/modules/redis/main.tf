resource "azurerm_redis_cache" "this" {
  name                          = "${var.project}-${var.environment}-redis"
  resource_group_name           = var.resource_group_name
  location                      = var.location
  capacity                      = var.capacity
  family                        = var.family
  sku_name                      = var.sku_name
  non_ssl_port_enabled          = false
  minimum_tls_version           = "1.2"
  public_network_access_enabled = var.public_network_access_enabled

  redis_configuration {
    maxmemory_policy = var.maxmemory_policy
  }

  tags = var.tags
}

resource "azurerm_private_endpoint" "redis" {
  count               = var.private_endpoint_subnet_id == null ? 0 : 1
  name                = "${var.project}-${var.environment}-redis-pe"
  resource_group_name = var.resource_group_name
  location            = var.location
  subnet_id           = var.private_endpoint_subnet_id

  private_service_connection {
    name                           = "${var.project}-${var.environment}-redis-psc"
    private_connection_resource_id = azurerm_redis_cache.this.id
    is_manual_connection           = false
    subresource_names              = ["redisCache"]
  }

  tags = var.tags
}
