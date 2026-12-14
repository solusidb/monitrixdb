# Example policy for workers
path "secret/data/dbaas/*" {
  capabilities = ["read"]
}

path "transit/*" {
  capabilities = ["update", "read"]
}































