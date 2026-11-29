import mimetypes
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, RedirectResponse

from .auth import access_user

ROOT = Path(__file__).resolve().parents[1]
GAME_ROOT = ROOT / "games"
CATALOG = {
    "snowzippy": ("SnowZippy", "Бесконечный раннер с препятствиями, монетами и рекордами."),
    "hogwarts": ("Ворота Хогвартса", "Интерактивная история о вылазке за пределы Хогвартса."),
}
UNITY_TYPES = {
    ".wasm": "application/wasm",
    ".js": "application/javascript",
    ".data": "application/octet-stream",
    ".unityweb": "application/octet-stream",
    ".bundle": "application/octet-stream",
}

router = APIRouter()


def game_file(game_id: str, asset_path: str) -> Path:
    if game_id not in CATALOG:
        raise HTTPException(404, "Игра не найдена.")
    if "\\" in asset_path or any(part.startswith(".") for part in asset_path.split("/")):
        raise HTTPException(404, "Файл не найден.")
    root = GAME_ROOT / game_id
    try:
        path = (root / asset_path).resolve()
    except (ValueError, OSError, RuntimeError):
        raise HTTPException(404, "Файл не найден.") from None
    if not path.is_relative_to(root) or not path.is_file():
        raise HTTPException(404, "Файл не найден.")
    return path


def require_access(request: Request, *, is_asset: bool = False) -> None:
    if not access_user(request, allow_previous=is_asset):
        raise HTTPException(401, "Требуется вход.")


@router.get("/api/games")
def games(request: Request):
    require_access(request)
    return [
        {
            "id": key, "title": title, "description": description,
            "image": f"/ui/art/{key}.webp",
            "play_url": f"/play/{key}", "frame_url": f"/games/{key}/",
            "available": (GAME_ROOT / key / "index.html").is_file(),
        }
        for key, (title, description) in CATALOG.items()
    ]


@router.get("/play/{game_id}", include_in_schema=False)
def player(request: Request, game_id: str):
    if game_id not in CATALOG:
        raise HTTPException(404, "Игра не найдена.")
    if not access_user(request):
        return RedirectResponse(f"/?next=/play/{game_id}", status_code=303)
    game_file(game_id, "index.html")
    return FileResponse(ROOT / "app" / "player.html", media_type="text/html")


@router.api_route("/games/{game_id}", methods=["GET", "HEAD"], include_in_schema=False)
def game_redirect(request: Request, game_id: str):
    require_access(request, is_asset=True)
    game_file(game_id, "index.html")
    return RedirectResponse(f"/games/{game_id}/", status_code=307)


@router.api_route("/games/{game_id}/{asset_path:path}", methods=["GET", "HEAD"], include_in_schema=False)
def game_asset(request: Request, game_id: str, asset_path: str):
    require_access(request, is_asset=True)
    path = game_file(game_id, asset_path or "index.html")
    suffix = path.suffix.lower()
    headers = {}
    media_file = path
    if suffix in {".gz", ".br"}:
        headers["Content-Encoding"] = {".gz": "gzip", ".br": "br"}[suffix]
        media_file = path.with_suffix("")
    media_type = (
        UNITY_TYPES.get(media_file.suffix.lower())
        or mimetypes.guess_type(media_file.name)[0]
        or "application/octet-stream"
    )
    return FileResponse(path, media_type=media_type, headers=headers)
