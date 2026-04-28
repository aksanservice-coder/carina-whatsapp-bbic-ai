class GraphStorageService:
    def upload_document(self, local_docx_path: str, folder_path: str | None = None) -> dict:
        _ = (local_docx_path, folder_path)
        return {
            "graph_item_id": "stub-item-id",
            "graph_web_url": "https://example.sharepoint.com/stub-item",
        }
