from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "carina-ai-mvp"
    app_env: str = "dev"
    log_level: str = "INFO"
    database_url: str = "sqlite:///./carina.db"
    whatsapp_enabled: bool = False
    whatsapp_verify_token: str = "replace_me"
    whatsapp_app_secret: str = "replace_me"
    whatsapp_access_token: str = "replace_me"
    whatsapp_phone_number_id: str = "replace_me"
    whatsapp_graph_api_version: str = "v23.0"
    whatsapp_timeout_sec: int = 30
    whatsapp_retry_max: int = 2
    whatsapp_media_dir: str = "incoming_audio"
    whatsapp_media_encryption_key: str = "replace_me"
    whatsapp_media_retention_hours: int = 72
    azure_openai_enabled: bool = False
    azure_openai_endpoint: str = "https://example.openai.azure.com/"
    azure_openai_api_key: str = "replace_me"
    azure_openai_deployment: str = "replace_me"
    azure_openai_api_version: str = "2024-10-21"
    azure_openai_timeout_sec: int = 30
    azure_openai_retry_max: int = 2
    azure_openai_temperature: float = 0.0
    azure_openai_max_tokens: int = 1200
    azure_openai_seed: int | None = 42
    bbic_prompt_version: str = "bbic_v1"
    graph_tenant_id: str = "replace_me"
    graph_client_id: str = "replace_me"
    graph_enabled: bool = False
    graph_auth_mode: str = "certificate"
    graph_cert_path: str = "replace_me"
    graph_cert_password: str = "replace_me"
    graph_cert_thumbprint: str = "replace_me"
    graph_site_id: str = "replace_me"
    graph_drive_id: str = "replace_me"
    graph_site_hostname: str = "contoso.sharepoint.com"
    graph_site_path: str = "/sites/replace_me"
    graph_root_folder: str = "CarinaAI"
    graph_upload_simple_max_mb: int = 250
    graph_upload_session_chunk_mb: int = 5
    graph_timeout_sec: int = 60
    graph_retry_max: int = 3
    whisper_model_size: str = "small"
    whisper_compute_type: str = "int8"
    whisper_language: str = "sv"
    whisper_device: str = "cpu"
    whisper_model_cache_dir: str | None = None
    transcription_mock_enabled: bool = True
    document_output_dir: str = "generated_documents"
    readiness_require_env_file: bool = True

    model_config = SettingsConfigDict(env_file=".env", case_sensitive=False, extra="ignore")


settings = Settings()
