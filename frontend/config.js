// Public runtime configuration (no secrets here!).
// During GitHub Actions deployment, this file is overwritten with cloud endpoints & public IDs.
window.RENT_AND_DRIVE_CONFIG = {
  apiBaseUrl: "http://127.0.0.1:8000",
  entraClientId: "",
  entraTenantId: "common",
  ga4MeasurementId: "",
  environment: "local"
};
