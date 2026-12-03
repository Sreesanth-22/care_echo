from fastapi import APIRouter, HTTPException
from services import template_service

router = APIRouter(prefix="/api/templates")

@router.get("/{template_id}")
def get_template(template_id: str):
    template = template_service.load_template(template_id)
    if not template:
        raise HTTPException(status_code=404, detail="Template not found")
    return template