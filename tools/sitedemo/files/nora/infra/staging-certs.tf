module "staging_certs" {
  source   = "./modules/certs"
  domains  = ["staging.shop.example", "api.staging.shop.example"]
  renew_at = "30d"
}
