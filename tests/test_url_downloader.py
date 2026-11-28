import os
import unittest
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient

from backend.main import app
from backend.db import get_project, get_db_connection
from backend.url_downloader import fetch_video_info, download_video_from_url
from backend.task_queue import cancel_project_job, is_cancelled

client = TestClient(app)

class TestUrlDownloader(unittest.TestCase):
    def test_inspect_url_empty_validation(self):
        """Test validation when empty URL is sent to /api/projects/inspect-url"""
        res = client.post("/api/projects/inspect-url", json={"url": "   "})
        self.assertEqual(res.status_code, 400)

    @patch("backend.url_downloader.yt_dlp.YoutubeDL")
    def test_inspect_url_success(self, mock_ydl_class):
        """Test inspecting a YouTube URL and extracting metadata without downloading"""
        mock_instance = MagicMock()
        mock_instance.extract_info.return_value = {
            "title": "Lex Fridman Podcast #400 with Sam Altman",
            "channel": "Lex Fridman",
            "duration": 7240.0,
            "thumbnail": "https://img.youtube.com/vi/mock/maxresdefault.jpg",
            "description": "Sam Altman discusses OpenAI, GPT-5, and AGI.",
            "is_live": False,
            "view_count": 1500000,
            "webpage_url": "https://www.youtube.com/watch?v=mock123"
        }
        mock_ydl_class.return_value.__enter__.return_value = mock_instance

        res = client.post("/api/projects/inspect-url", json={"url": "https://www.youtube.com/watch?v=mock123"})
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["status"], "success")
        self.assertEqual(data["info"]["title"], "Lex Fridman Podcast #400 with Sam Altman")
        self.assertEqual(data["info"]["uploader"], "Lex Fridman")
        self.assertEqual(data["info"]["duration"], 7240.0)
        self.assertEqual(data["info"]["is_live"], False)

    @patch("backend.api.fetch_video_info")
    def test_create_project_from_url(self, mock_fetch):
        """Test creating a new auto-clipping project from a YouTube link"""
        mock_fetch.return_value = {
            "title": "Lex Fridman Podcast #400",
            "uploader": "Lex Fridman",
            "duration": 3600.0,
            "thumbnail": "https://img.youtube.com/vi/mock/hqdefault.jpg"
        }

        payload = {
            "url": "https://www.youtube.com/watch?v=mock456",
            "title": "Custom Lex Ep 400",
            "auto_start": False,
            "aspect_ratio": "9:16",
            "target_clips": 10,
            "layout": "split_screen_gaming"
        }

        res = client.post("/api/projects/from-url", json=payload)
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data["status"], "success")
        self.assertIn("project_id", data)
        self.assertEqual(data["title"], "Custom Lex Ep 400")

        # Also test form data with layout
        form_res = client.post(
            "/api/projects/from-url",
            data={
                "url": "https://www.youtube.com/watch?v=mock456",
                "title": "Form Lex Ep 400",
                "auto_start": "false",
                "aspect_ratio": "9:16",
                "target_clips": "1",
                "layout": "split_screen_gaming"
            }
        )
        self.assertEqual(form_res.status_code, 200)
        form_data = form_res.json()
        self.assertEqual(form_data["status"], "success")

        # Verify DB entry
        proj = get_project(data["project_id"])
        self.assertIsNotNone(proj)
        self.assertEqual(proj["source_url"], "https://www.youtube.com/watch?v=mock456")
        self.assertEqual(proj["title"], "Custom Lex Ep 400")

    @patch("backend.task_queue.fetch_video_info")
    @patch("backend.task_queue.download_audio_head_from_url")
    def test_task_queue_url_download_handling(self, mock_audio_head, mock_info):
        """Test task worker handles URL projects using the fast stream audio ingestion pipeline"""
        from backend.task_queue import ProcessingWorker
        from backend.db import create_project

        mock_info.return_value = {
            "title": "Mock Stream",
            "duration": 120.0,
            "width": 1280,
            "height": 720,
            "fps": 30.0
        }
        test_audio = "storage/test_audio.wav"
        mock_audio_head.return_value = test_audio

        proj_id = create_project(
            title="URL Test Project",
            original_filename="url_test.mp4",
            file_path="https://www.youtube.com/watch?v=mock999",
            file_size=0,
            source_url="https://www.youtube.com/watch?v=mock999"
        )

        worker = ProcessingWorker()
        
        with patch("backend.task_queue.find_instant_first_candidate") as mock_find:
            mock_find.side_effect = Exception("Stop after fast candidate detection for unit test")
            try:
                worker._process_project_pipeline(proj_id)
            except Exception:
                pass

        mock_info.assert_called_once()
        mock_audio_head.assert_called_once()

if __name__ == "__main__":
    unittest.main()
