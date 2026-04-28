from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "carina-ai-mvp"
    app_env: str = "dev"
    log_level: str = "INFO"
    database_url: str = "sqlite:///./carina.db"
    whatsapp_verify_token: str = "replace_me"
    whatsapp_app_secret: str = "replace_me"
    azure_openai_endpoint: str = "https://example.openai.azure.com/"
    azure_openai_api_key: str = "replace_me"
    azure_openai_deployment: str = "replace_me"
    graph_tenant_id: str = "replace_me"
    graph_client_id: str = "replace_me"
    graph_cert_thumbprint: str = "replace_me"
    graph_site_id: str = "replace_me"
    graph_drive_id: str = "replace_me"
    whisper_model_size: str = "small"
    whisper_compute_type: str = "int8"
    whisper_language: str = "sv"
    whisper_device: str = "cpu"
    whisper_model_cache_dir: str | None = None
    transcription_mock_enabled: bool = True
    document_output_dir: str = "generated_documents"

    model_config = SettingsConfigDict(env_file=".env", case_sensitive=False, extra="ignore")


settings = Settings()
