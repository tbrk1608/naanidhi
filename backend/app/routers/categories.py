from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import asc, select, update
from sqlalchemy.orm import Session

from app.database import get_db
from app.models import Category
from app.routers.auth import require_unlocked
from app.schemas import CategoryCreate, CategoryOut, CategoryUpdate

router = APIRouter(prefix="/api/categories", tags=["categories"], dependencies=[Depends(require_unlocked)])

VALID_GROUPS = ("Income", "Fixed", "Flexible", "Savings", "Transfer")
_GROUP_RANK = {g: i for i, g in enumerate(VALID_GROUPS)}


def _validate_group(group_name: str) -> str:
    cleaned = group_name.strip()
    if cleaned not in VALID_GROUPS:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid group '{group_name}'. Must be one of: {', '.join(VALID_GROUPS)}.",
        )
    return cleaned


def _serialize_categories(rows: list[Category]) -> list[CategoryOut]:
    by_id = {r.id: r for r in rows}
    ordered: list[Category] = []
    visited: set[uuid.UUID] = set()

    def _visit(cat: Category) -> None:
        if cat.id in visited:
            return
        visited.add(cat.id)
        ordered.append(cat)
        children = sorted(
            [r for r in rows if r.parent_id == cat.id],
            key=lambda r: (r.sort_order, r.name.lower()),
        )
        for child in children:
            _visit(child)

    roots = sorted(
        [r for r in rows if r.parent_id is None or r.parent_id not in by_id],
        key=lambda r: (_GROUP_RANK.get(r.group_name, 99), r.sort_order, r.name.lower()),
    )
    for root in roots:
        _visit(root)

    # Catch any theoretical detached cycles defensively
    for row in sorted(rows, key=lambda r: (_GROUP_RANK.get(r.group_name, 99), r.sort_order, r.name.lower())):
        if row.id not in visited:
            ordered.append(row)

    out: list[CategoryOut] = []
    for cat in ordered:
        parent = by_id.get(cat.parent_id) if cat.parent_id else None
        out.append(
            CategoryOut(
                id=cat.id,
                parent_id=cat.parent_id,
                parent_name=parent.name if parent else None,
                group_name=cat.group_name,
                name=cat.name,
                icon=cat.icon,
                color=cat.color,
                is_system=cat.is_system,
                sort_order=cat.sort_order,
            )
        )
    return out


def _check_no_cycle(db: Session, category_id: uuid.UUID, candidate_parent_id: uuid.UUID) -> None:
    if candidate_parent_id == category_id:
        raise HTTPException(status_code=400, detail="A category cannot be its own parent.")
    seen: set[uuid.UUID] = {category_id}
    curr_id: uuid.UUID | None = candidate_parent_id
    while curr_id is not None:
        if curr_id in seen:
            raise HTTPException(status_code=400, detail="Cannot create a circular parent/subcategory hierarchy.")
        seen.add(curr_id)
        curr = db.get(Category, curr_id)
        if not curr:
            raise HTTPException(status_code=404, detail="Parent category not found.")
        curr_id = curr.parent_id


def _update_descendant_groups(db: Session, root_id: uuid.UUID, new_group: str) -> None:
    all_cats = list(db.scalars(select(Category)).all())
    children_map: dict[uuid.UUID | None, list[Category]] = {}
    for c in all_cats:
        children_map.setdefault(c.parent_id, []).append(c)

    stack = list(children_map.get(root_id, []))
    seen: set[uuid.UUID] = {root_id}
    while stack:
        node = stack.pop()
        if node.id in seen:
            continue
        seen.add(node.id)
        node.group_name = new_group
        stack.extend(children_map.get(node.id, []))


@router.get("", response_model=list[CategoryOut])
def list_categories(db: Session = Depends(get_db)) -> list[CategoryOut]:
    rows = list(db.scalars(select(Category).order_by(asc(Category.sort_order), asc(Category.name))).all())
    return _serialize_categories(rows)


@router.post("", response_model=CategoryOut, status_code=201)
def create_category(payload: CategoryCreate, db: Session = Depends(get_db)) -> CategoryOut:
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="Category name cannot be empty.")
    existing = db.scalar(select(Category).where(Category.name == name))
    if existing:
        raise HTTPException(status_code=409, detail="Category already exists.")

    group_name = _validate_group(payload.group_name)
    parent: Category | None = None
    if payload.parent_id is not None:
        parent = db.get(Category, payload.parent_id)
        if not parent:
            raise HTTPException(status_code=404, detail="Parent category not found.")
        if parent.group_name != group_name:
            raise HTTPException(
                status_code=400,
                detail=f"Subcategory must belong to the same group as parent '{parent.name}' ({parent.group_name}).",
            )

    cat = Category(
        group_name=group_name,
        name=name,
        parent_id=payload.parent_id,
        icon=payload.icon,
        color=payload.color,
        sort_order=payload.sort_order,
        is_system=False,
    )
    db.add(cat)
    db.commit()
    db.refresh(cat)
    return CategoryOut(
        id=cat.id,
        parent_id=cat.parent_id,
        parent_name=parent.name if parent else None,
        group_name=cat.group_name,
        name=cat.name,
        icon=cat.icon,
        color=cat.color,
        is_system=cat.is_system,
        sort_order=cat.sort_order,
    )


@router.patch("/{category_id}", response_model=CategoryOut)
def update_category(
    category_id: uuid.UUID,
    payload: CategoryUpdate,
    db: Session = Depends(get_db),
) -> CategoryOut:
    cat = db.get(Category, category_id)
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found.")

    if payload.name is not None:
        new_name = payload.name.strip()
        if not new_name:
            raise HTTPException(status_code=400, detail="Category name cannot be empty.")
        if new_name != cat.name:
            conflict = db.scalar(
                select(Category).where(Category.name == new_name, Category.id != category_id)
            )
            if conflict:
                raise HTTPException(status_code=409, detail="Another category with that name already exists.")
            cat.name = new_name

    new_group = cat.group_name
    if payload.group_name is not None:
        new_group = _validate_group(payload.group_name)

    if payload.clear_parent:
        cat.parent_id = None
    elif payload.parent_id is not None:
        _check_no_cycle(db, category_id, payload.parent_id)
        parent = db.get(Category, payload.parent_id)
        if not parent:
            raise HTTPException(status_code=404, detail="Parent category not found.")
        if payload.group_name is None:
            new_group = parent.group_name
        elif parent.group_name != new_group:
            raise HTTPException(
                status_code=400,
                detail=f"Subcategory must belong to the same group as parent '{parent.name}' ({parent.group_name}).",
            )
        cat.parent_id = parent.id
    elif payload.group_name is not None and cat.parent_id is not None:
        # Moving a subcategory to a different group detaches it from its old-group parent
        current_parent = db.get(Category, cat.parent_id)
        if current_parent and current_parent.group_name != new_group:
            cat.parent_id = None

    group_changed = new_group != cat.group_name
    cat.group_name = new_group

    if payload.icon is not None:
        cat.icon = payload.icon
    if payload.color is not None:
        cat.color = payload.color
    if payload.sort_order is not None:
        cat.sort_order = payload.sort_order

    if group_changed:
        _update_descendant_groups(db, cat.id, new_group)

    db.commit()
    db.refresh(cat)

    parent_obj = db.get(Category, cat.parent_id) if cat.parent_id else None
    return CategoryOut(
        id=cat.id,
        parent_id=cat.parent_id,
        parent_name=parent_obj.name if parent_obj else None,
        group_name=cat.group_name,
        name=cat.name,
        icon=cat.icon,
        color=cat.color,
        is_system=cat.is_system,
        sort_order=cat.sort_order,
    )


@router.delete("/{category_id}")
def delete_category(category_id: uuid.UUID, db: Session = Depends(get_db)) -> dict[str, bool]:
    cat = db.get(Category, category_id)
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found.")
    if cat.is_system:
        raise HTTPException(status_code=400, detail="System categories cannot be deleted.")

    # Promote any direct subcategories to top-level so they aren't orphaned
    db.execute(
        update(Category).where(Category.parent_id == category_id).values(parent_id=None)
    )
    db.delete(cat)
    db.commit()
    return {"deleted": True}
