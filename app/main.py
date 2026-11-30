import os
import re
import time as pytime
import traceback
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal

import jwt
from fastapi import Depends, FastAPI, File, HTTPException, Response, UploadFile
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from app.database.connection import get_db
from app.llm2 import chat_with_llm
from app.models.task import normalize_category
from app.schemas.chat_response import ChatResponse
from app.services.analytics_services import AnalyticsService
from app.services.habit_log_services import HabitLogService
from app.services.password_reset_services import PasswordResetService
from app.services.task_services import TaskService
from app.services.user_services import UserService

app = FastAPI()

# =========================================================================
# 🔐 تنظیمات امنیتی JWT و احراز هویت
# =========================================================================
JWT_SECRET = os.getenv("JWT_SECRET", "CHANGE_THIS_SUPER_SECRET_KEY_IN_ENV")
JWT_ALGORITHM = "HS256"
JWT_EXPIRE_DAYS = 30
PUBLIC_BASE_URL = os.getenv("PUBLIC_BASE_URL", "https://esiiiiiiipalang.shop").rstrip("/")

security = HTTPBearer(auto_error=False)
EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ALLOWED_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB


@app.on_event("startup")
def ensure_extra_tables():
    db = get_db()
    try:
        with db.cursor() as cur:
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS user_avatars (
                    user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    content_type TEXT NOT NULL,
                    image_data BYTEA NOT NULL,
                    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
            cur.execute(
                """
                CREATE TABLE IF NOT EXISTS floating_tasks (
                    id TEXT PRIMARY KEY,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    tag TEXT NOT NULL DEFAULT 'شخصی 📌',
                    color_hex TEXT NOT NULL DEFAULT '#7C3AED',
                    is_completed BOOLEAN NOT NULL DEFAULT FALSE,
                    position INTEGER NOT NULL DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
                """
            )
        db.commit()
    except Exception as e:
        db.rollback()
        print(f"Startup table creation warning: {e}")
    finally:
        db.close()


def create_access_token(user_id: int) -> str:
    payload = {
        "sub": str(user_id),
        "iat": datetime.now(timezone.utc),
        "exp": datetime.now(timezone.utc) + timedelta(days=JWT_EXPIRE_DAYS),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


def get_current_user_id(
    credentials: HTTPAuthorizationCredentials | None = Depends(security),
) -> int:
    if credentials is None or not credentials.credentials:
        raise HTTPException(
            status_code=401,
            detail="توکن احراز هویت ارسال نشده است. لطفاً دوباره وارد شوید.",
        )
    try:
        payload = jwt.decode(
            credentials.credentials,
            JWT_SECRET,
            algorithms=[JWT_ALGORITHM],
        )
        sub = payload.get("sub")
        if sub is None:
            raise ValueError("Missing subject")
        return int(sub)
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=401,
            detail="نشست شما منقضی شده است. لطفاً دوباره وارد شوید.",
        )
    except Exception:
        raise HTTPException(
            status_code=401,
            detail="توکن احراز هویت نامعتبر است.",
        )


def verify_user_access(requested_user_id: int, current_user_id: int) -> None:
    if requested_user_id != current_user_id:
        raise HTTPException(
            status_code=403,
            detail="شما مجاز به دسترسی به اطلاعات این کاربر نیستید.",
        )


def validate_email_format(email: str | None) -> str:
    clean = (email or "").strip().lower()
    if not clean or not EMAIL_REGEX.match(clean):
        raise HTTPException(status_code=400, detail="فرمت ایمیل واردشده معتبر نیست.")
    return clean


# =========================================================================
# 📦 مدل‌های ورودی (JSON Body)
# =========================================================================
class LoginRequest(BaseModel):
    email: str
    password: str


class SignupRequest(BaseModel):
    username: str | None = None
    email: str
    password: str
    timezone: str = "Asia/Tehran"


class ChangePasswordRequest(BaseModel):
    user_id: int
    old_password: str
    new_password: str


class ForgotPasswordRequest(BaseModel):
    email: str


class VerifyResetCodeRequest(BaseModel):
    email: str
    code: str


class ResetPasswordRequest(BaseModel):
    reset_token: str
    new_password: str


class UpdateUsernameRequest(BaseModel):
    username: str


class UpdateEmailRequest(BaseModel):
    new_email: str


class SleepTimeRequest(BaseModel):
    wake_up_time: time
    sleep_time: time


class HabitStatusRequest(BaseModel):
    scheduled_date: date
    status: Literal["completed", "missed"]


class TaskUpdate(BaseModel):
    title: str
    description: str | None = None
    status: str
    start_at: str | None = None
    end_at: str | None = None
    category: str | None = None


class FloatingTaskCreate(BaseModel):
    id: str
    title: str
    tag: str = "شخصی 📌"
    color_hex: str = "#7C3AED"
    is_completed: bool = False
    position: int = 0


class FloatingTaskUpdate(BaseModel):
    title: str | None = None
    tag: str | None = None
    color_hex: str | None = None
    is_completed: bool | None = None
    position: int | None = None


# =========================================================================
# 🌐 مسیرهای عمومی و احراز هویت
# =========================================================================
@app.get("/")
def home():
    return {"message": "Planner API is running"}


@app.post("/signup")
def signup(payload: SignupRequest):
    clean_email = validate_email_format(payload.email)
    if len(payload.password) < 8:
        raise HTTPException(status_code=400, detail="رمز عبور باید حداقل ۸ کاراکتر باشد.")

    user_service = UserService()
    try:
        user = user_service.create_user(
            username=payload.username.strip() if payload.username else None,
            email=clean_email,
            password=payload.password,
            timezone=payload.timezone,
        )
        access_token = create_access_token(user.id)
        return {
            "success": True,
            "message": "User created successfully",
            "access_token": access_token,
            "token_type": "bearer",
            "user": {
                "id": user.id,
                "username": user.username,
                "email": user.email,
                "timezone": user.timezone,
                "created_at": user.created_at,
                "updated_at": user.updated_at,
                "subscription_level": user.subscription_level,
                "active_days_streak": user.active_days_streak,
                "profile_image_uri": user.profile_image_uri,
            },
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        user_service.repository.db.close()


@app.post("/login")
def login(payload: LoginRequest):
    clean_email = validate_email_format(payload.email)
    user_service = UserService()
    try:
        user = user_service.login(email=clean_email, password=payload.password)
        if user is None:
            raise HTTPException(status_code=401, detail="ایمیل یا رمز عبور اشتباه است.")

        access_token = create_access_token(user.id)
        return {
            "success": True,
            "message": "Login successful",
            "access_token": access_token,
            "token_type": "bearer",
            "user": {
                "id": user.id,
                "username": user.username,
                "email": user.email,
                "timezone": user.timezone,
                "created_at": user.created_at,
                "updated_at": user.updated_at,
                "subscription_level": user.subscription_level,
                "active_days_streak": user.active_days_streak,
                "profile_image_uri": user.profile_image_uri,
                "last_login_date": str(user.last_login_date) if user.last_login_date else None,
            },
        }
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        user_service.repository.db.close()


@app.post("/forgot-password")
def forgot_password(payload: ForgotPasswordRequest):
    clean_email = validate_email_format(payload.email)
    db = get_db()
    service = PasswordResetService(db)
    try:
        return service.send_code(email=clean_email)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        db.close()


@app.post("/verify-reset-code")
def verify_reset_code(payload: VerifyResetCodeRequest):
    clean_email = validate_email_format(payload.email)
    db = get_db()
    service = PasswordResetService(db)
    try:
        return service.verify_code(email=clean_email, code=payload.code.strip())
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        db.close()


@app.post("/reset-password")
def reset_password(payload: ResetPasswordRequest):
    if len(payload.new_password) < 8:
        raise HTTPException(status_code=400, detail="رمز عبور جدید باید حداقل ۸ کاراکتر باشد.")

    db = get_db()
    service = PasswordResetService(db)
    try:
        return service.reset_password(
            reset_token=payload.reset_token.strip(),
            new_password=payload.new_password,
        )
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        db.close()


@app.get("/profile/{user_id}/avatar")
def get_profile_avatar(user_id: int):
    db = get_db()
    try:
        with db.cursor() as cursor:
            cursor.execute(
                "SELECT content_type, image_data FROM user_avatars WHERE user_id = %s;",
                (user_id,),
            )
            row = cursor.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="تصویر پروفایل یافت نشد.")
            return Response(
                content=bytes(row[1]),
                media_type=row[0],
                headers={"Cache-Control": "public, max-age=86400"},
            )
    finally:
        db.close()


# =========================================================================
# 🔒 مسیرهای محافظت‌شده با JWT
# =========================================================================
@app.post("/chat", response_model=ChatResponse)
def chat(
    user_message: str,
    user_id: int,
    current_user_id: int = Depends(get_current_user_id),
):
    verify_user_access(user_id, current_user_id)
    try:
        return chat_with_llm(user_message, current_user_id)
    except Exception as e:
        print(f"Error in /chat: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="خطا در پردازش پیام توسط دستیار هوشمند.")


@app.get("/tasks")
def get_user_tasks(
    user_id: int,
    date: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    current_user_id: int = Depends(get_current_user_id),
):
    verify_user_access(user_id, current_user_id)
    task_service = TaskService()
    try:
        tasks = task_service.get_tasks(
            user_id=current_user_id,
            date=date,
            start_date=start_date,
            end_date=end_date,
        )
        return {
            "tasks": [
                {
                    "id": t.id,
                    "title": t.title,
                    "description": t.description,
                    "start_at": t.start_at.isoformat() if t.start_at else None,
                    "end_at": t.end_at.isoformat() if t.end_at else None,
                    "status": t.status,
                    "category": normalize_category(getattr(t, "category", None)),
                }
                for t in tasks
            ]
        }
    except Exception as e:
        print(f"Error in /tasks: {e}")
        raise HTTPException(status_code=400, detail="خطا در دریافت لیست برنامه‌ها.")
    finally:
        task_service.repository.db.close()


@app.delete("/tasks/{task_id}")
def delete_task_endpoint(
    task_id: int,
    user_id: int,
    current_user_id: int = Depends(get_current_user_id),
):
    verify_user_access(user_id, current_user_id)
    task_service = TaskService()
    try:
        success = task_service.delete_task(task_id=task_id, user_id=current_user_id)
        return {
            "success": bool(success),
            "message": "برنامه حذف شد." if success else "برنامه مورد نظر یافت نشد.",
        }
    finally:
        task_service.repository.db.close()


@app.put("/tasks/{task_id}")
def update_task_endpoint(
    task_id: int,
    payload: TaskUpdate,
    current_user_id: int = Depends(get_current_user_id),
):
    task_service = TaskService()
    db = task_service.repository.db
    try:
        with db.cursor() as cursor:
            cursor.execute("SELECT user_id FROM tasks WHERE id = %s;", (task_id,))
            row = cursor.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="برنامه مورد نظر یافت نشد.")
            if row[0] != current_user_id:
                raise HTTPException(status_code=403, detail="شما مجاز به ویرایش این برنامه نیستید.")

        success = task_service.update_task(
            task_id=task_id,
            title=payload.title,
            description=payload.description,
            status=payload.status,
            start_at=payload.start_at,
            category=payload.category,
        )

        if success and payload.end_at:
            with db.cursor() as cursor:
                cursor.execute(
                    "UPDATE tasks SET end_at = %s WHERE id = %s AND user_id = %s;",
                    (payload.end_at, task_id, current_user_id),
                )
            db.commit()

        return {
            "success": bool(success),
            "message": "تغییرات با موفقیت ذخیره شد." if success else "خطا در ویرایش برنامه.",
        }
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        print(f"Error in PUT /tasks/{task_id}: {e}")
        raise HTTPException(status_code=500, detail="خطا در بروزرسانی برنامه.")
    finally:
        db.close()


# =========================================================================
# 📝 کارهای آزاد (Floating Tasks)
# =========================================================================
@app.get("/floating-tasks")
def get_floating_tasks(
    user_id: int,
    current_user_id: int = Depends(get_current_user_id),
):
    verify_user_access(user_id, current_user_id)
    db = get_db()
    try:
        with db.cursor() as cur:
            cur.execute(
                """
                SELECT id, title, tag, color_hex, is_completed, position
                FROM floating_tasks
                WHERE user_id = %s
                ORDER BY position ASC, created_at DESC;
                """,
                (current_user_id,),
            )
            rows = cur.fetchall()
        return {
            "tasks": [
                {
                    "id": r[0],
                    "title": r[1],
                    "tag": r[2],
                    "color_hex": r[3],
                    "is_completed": bool(r[4]),
                    "position": r[5],
                }
                for r in rows
            ]
        }
    finally:
        db.close()


@app.post("/floating-tasks")
def create_floating_task(
    user_id: int,
    payload: FloatingTaskCreate,
    current_user_id: int = Depends(get_current_user_id),
):
    verify_user_access(user_id, current_user_id)
    if not payload.title.strip():
        raise HTTPException(status_code=400, detail="عنوان کار آزاد نمی‌تواند خالی باشد.")
    db = get_db()
    try:
        with db.cursor() as cur:
            cur.execute(
                """
                INSERT INTO floating_tasks (id, user_id, title, tag, color_hex, is_completed, position)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (id) DO UPDATE SET
                    title = EXCLUDED.title,
                    tag = EXCLUDED.tag,
                    color_hex = EXCLUDED.color_hex,
                    is_completed = EXCLUDED.is_completed,
                    position = EXCLUDED.position;
                """,
                (
                    payload.id,
                    current_user_id,
                    payload.title.strip(),
                    payload.tag,
                    payload.color_hex,
                    payload.is_completed,
                    payload.position,
                ),
            )
        db.commit()
        return {"success": True, "message": "کار آزاد ثبت شد."}
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"خطا در ثبت کار آزاد: {e}")
    finally:
        db.close()


@app.put("/floating-tasks/{task_id}")
def update_floating_task(
    task_id: str,
    user_id: int,
    payload: FloatingTaskUpdate,
    current_user_id: int = Depends(get_current_user_id),
):
    verify_user_access(user_id, current_user_id)
    db = get_db()
    try:
        fields = []
        values = []
        if payload.title is not None:
            fields.append("title = %s")
            values.append(payload.title.strip())
        if payload.tag is not None:
            fields.append("tag = %s")
            values.append(payload.tag)
        if payload.color_hex is not None:
            fields.append("color_hex = %s")
            values.append(payload.color_hex)
        if payload.is_completed is not None:
            fields.append("is_completed = %s")
            values.append(payload.is_completed)
        if payload.position is not None:
            fields.append("position = %s")
            values.append(payload.position)

        if not fields:
            return {"success": True, "message": "تغییری ارسال نشد."}

        values.extend([task_id, current_user_id])
        with db.cursor() as cur:
            cur.execute(
                f"UPDATE floating_tasks SET {', '.join(fields)} WHERE id = %s AND user_id = %s;",
                tuple(values),
            )
            if cur.rowcount == 0:
                raise HTTPException(status_code=404, detail="کار آزاد یافت نشد.")
        db.commit()
        return {"success": True, "message": "کار آزاد بروزرسانی شد."}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        raise HTTPException(status_code=500, detail=f"خطا در بروزرسانی کار آزاد: {e}")
    finally:
        db.close()


@app.delete("/floating-tasks/{task_id}")
def delete_floating_task(
    task_id: str,
    user_id: int,
    current_user_id: int = Depends(get_current_user_id),
):
    verify_user_access(user_id, current_user_id)
    db = get_db()
    try:
        with db.cursor() as cur:
            cur.execute(
                "DELETE FROM floating_tasks WHERE id = %s AND user_id = %s;",
                (task_id, current_user_id),
            )
        db.commit()
        return {"success": True, "message": "کار آزاد حذف شد."}
    finally:
        db.close()


# =========================================================================
# 👤 پروفایل کاربری، تغییر نام، ایمیل و تصویر
# =========================================================================
@app.get("/profile/{user_id}")
def get_user_profile(
    user_id: int,
    current_user_id: int = Depends(get_current_user_id),
):
    verify_user_access(user_id, current_user_id)
    user_service = UserService()
    db = user_service.repository.db

    try:
        user = user_service.get_user(current_user_id)
        if not user:
            raise HTTPException(status_code=404, detail="کاربر یافت نشد.")

        try:
            with db.cursor() as cursor:
                cursor.execute(
                    """
                    UPDATE users
                    SET active_days_streak = CASE
                        WHEN last_login_date = CURRENT_DATE - 1 THEN active_days_streak + 1
                        WHEN last_login_date = CURRENT_DATE THEN active_days_streak
                        ELSE 1
                    END,
                    last_login_date = CURRENT_DATE
                    WHERE id = %s;
                    """,
                    (current_user_id,),
                )
            db.commit()
        except Exception as e:
            db.rollback()
            print(f"❌ Error updating login streak: {e}")

        with db.cursor() as cursor:
            cursor.execute(
                "SELECT COUNT(*) FROM tasks WHERE user_id = %s AND status = 'completed';",
                (current_user_id,),
            )
            completed_tasks = cursor.fetchone()[0]

        with db.cursor() as cursor:
            cursor.execute(
                "SELECT wake_up_time, sleep_time FROM user_preferences WHERE user_id = %s;",
                (current_user_id,),
            )
            pref_row = cursor.fetchone()
            wake_up_time = pref_row[0].strftime("%H:%M") if pref_row and pref_row[0] else None
            sleep_time = pref_row[1].strftime("%H:%M") if pref_row and pref_row[1] else None

        with db.cursor() as cursor:
            cursor.execute(
                """
                SELECT id, title, streak_count,
                       (last_completed_date = CURRENT_DATE) AS is_completed_today,
                       weekdays, reminder_time, checkin_time,
                       estimated_duration_minutes, frequency_type,
                       day_of_month, description, category
                FROM habits
                WHERE user_id = %s
                  AND COALESCE(active, TRUE) = TRUE
                  AND COALESCE(is_active, TRUE) = TRUE;
                """,
                (current_user_id,),
            )
            habits_rows = cursor.fetchall()
            habits = [
                {
                    "id": r[0],
                    "title": r[1],
                    "streak_count": r[2],
                    "is_completed_today": bool(r[3]),
                    "weekdays": r[4] if r[4] else [],
                    "reminder_time": str(r[5]) if r[5] else (str(r[6]) if r[6] else "08:00"),
                    "checkin_time": str(r[6]) if r[6] else None,
                    "estimated_duration_minutes": r[7] if r[7] is not None else 60,
                    "frequency_type": r[8],
                    "day_of_month": r[9],
                    "description": r[10],
                    "category": normalize_category(r[11], default="goals_habits"),
                }
                for r in habits_rows
            ]

        updated_user = user_service.get_user(current_user_id)

        return {
            "name": updated_user.username or "کاربر هابیتو",
            "email": updated_user.email,
            "profile_image_uri": updated_user.profile_image_uri,
            "subscription_level": updated_user.subscription_level,
            "active_days_streak": updated_user.active_days_streak,
            "completed_tasks_count": completed_tasks,
            "wake_up_time": wake_up_time,
            "sleep_time": sleep_time,
            "habits": habits,
        }
    finally:
        db.close()


@app.put("/profile/username")
def update_username_endpoint(
    payload: UpdateUsernameRequest,
    current_user_id: int = Depends(get_current_user_id),
):
    clean_name = payload.username.strip()
    if not clean_name:
        raise HTTPException(status_code=400, detail="نام کاربری نمی‌تواند خالی باشد.")

    user_service = UserService()
    try:
        updated = user_service.repository.update_username(current_user_id, clean_name)
        if not updated:
            raise HTTPException(status_code=404, detail="کاربر یافت نشد.")
        return {"success": True, "message": "نام کاربری با موفقیت تغییر کرد.", "name": clean_name}
    finally:
        user_service.repository.db.close()


@app.put("/profile/email")
def update_email_endpoint(
    payload: UpdateEmailRequest,
    current_user_id: int = Depends(get_current_user_id),
):
    clean_email = validate_email_format(payload.new_email)
    user_service = UserService()
    try:
        existing = user_service.repository.get_by_email(clean_email)
        if existing and existing.id != current_user_id:
            raise HTTPException(status_code=400, detail="این ایمیل قبلاً ثبت شده است.")
        updated = user_service.repository.update_email(current_user_id, clean_email)
        if not updated:
            raise HTTPException(status_code=404, detail="کاربر یافت نشد.")
        return {"success": True, "message": "ایمیل با موفقیت تغییر کرد.", "email": clean_email}
    finally:
        user_service.repository.db.close()


@app.post("/profile/upload-image")
async def upload_profile_image(
    user_id: int,
    file: UploadFile = File(...),
    current_user_id: int = Depends(get_current_user_id),
):
    verify_user_access(user_id, current_user_id)

    if not file.content_type or not file.content_type.startswith("image/"):
        raise HTTPException(status_code=400, detail="فقط فایل‌های تصویری مجاز هستند.")

    original_name = file.filename or ""
    ext = original_name.rsplit(".", 1)[-1].lower() if "." in original_name else "jpg"
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise HTTPException(
            status_code=400,
            detail="فرمت تصویر مجاز نیست (فقط jpg، jpeg، png و webp).",
        )

    content = await file.read(MAX_IMAGE_SIZE_BYTES + 1)
    if len(content) > MAX_IMAGE_SIZE_BYTES:
        raise HTTPException(status_code=400, detail="حجم تصویر نباید بیشتر از ۵ مگابایت باشد.")

    db = get_db()
    try:
        version = int(pytime.time())
        image_url = f"{PUBLIC_BASE_URL}/profile/{current_user_id}/avatar?v={version}"

        with db.cursor() as cursor:
            cursor.execute(
                """
                INSERT INTO user_avatars (user_id, content_type, image_data, updated_at)
                VALUES (%s, %s, %s, CURRENT_TIMESTAMP)
                ON CONFLICT (user_id) DO UPDATE SET
                    content_type = EXCLUDED.content_type,
                    image_data = EXCLUDED.image_data,
                    updated_at = CURRENT_TIMESTAMP;
                """,
                (current_user_id, file.content_type, content),
            )
            cursor.execute(
                "UPDATE users SET profile_image_uri = %s WHERE id = %s;",
                (image_url, current_user_id),
            )
        db.commit()

        return {
            "success": True,
            "message": "عکس با موفقیت آپلود شد",
            "profile_image_uri": image_url,
        }
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        print(f"Error uploading profile image: {e}")
        raise HTTPException(status_code=500, detail="خطا در آپلود تصویر پروفایل.")
    finally:
        db.close()


@app.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    current_user_id: int = Depends(get_current_user_id),
):
    verify_user_access(payload.user_id, current_user_id)
    if len(payload.new_password) < 8:
        raise HTTPException(status_code=400, detail="رمز عبور جدید باید حداقل ۸ کاراکتر باشد.")

    user_services = UserService()
    try:
        result = user_services.change_password(
            current_user_id,
            payload.old_password,
            payload.new_password,
        )
        if isinstance(result, dict):
            return {
                "success": result.get("success", True),
                "message": result.get("message", "رمز عبور با موفقیت تغییر کرد."),
            }
        return {"success": True, "message": "رمز عبور با موفقیت تغییر کرد."}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        user_services.repository.db.close()


@app.post("/habits/{habit_id}/status")
def submit_habit_status(
    habit_id: int,
    payload: HabitStatusRequest,
    user_id: int,
    current_user_id: int = Depends(get_current_user_id),
):
    verify_user_access(user_id, current_user_id)
    user_service = UserService()
    db = user_service.repository.db
    try:
        service = HabitLogService(db)
        return service.create_log(
            habit_id=habit_id,
            user_id=current_user_id,
            scheduled_date=payload.scheduled_date,
            status=payload.status,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        traceback.print_exc()
        raise HTTPException(status_code=500, detail="خطا در ثبت وضعیت عادت.")
    finally:
        db.close()


@app.post("/habits/{habit_id}/complete")
def complete_habit_endpoint(
    habit_id: int,
    user_id: int,
    current_user_id: int = Depends(get_current_user_id),
):
    verify_user_access(user_id, current_user_id)
    db = get_db()
    try:
        with db.cursor() as cursor:
            cursor.execute(
                """
                UPDATE habits
                SET streak_count = CASE
                        WHEN last_completed_date = CURRENT_DATE THEN streak_count
                        WHEN last_completed_date = CURRENT_DATE - 1 THEN streak_count + 1
                        ELSE 1
                    END,
                    last_completed_date = CURRENT_DATE
                WHERE id = %s AND user_id = %s
                RETURNING id, streak_count;
                """,
                (habit_id, current_user_id),
            )
            row = cursor.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="عادت مورد نظر یافت نشد.")
        db.commit()
        return {"success": True, "message": "عادت با موفقیت تکمیل شد."}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        print(f"Error in /habits/{habit_id}/complete: {e}")
        raise HTTPException(status_code=500, detail="خطا در ثبت تکمیل عادت.")
    finally:
        db.close()


@app.post("/create_habit_log")
def create_habit_log(
    habit_id: int,
    user_id: int,
    scheduled_date: date,
    status: str = "completed",
    current_user_id: int = Depends(get_current_user_id),
):
    verify_user_access(user_id, current_user_id)
    db = get_db()
    service = HabitLogService(db)
    try:
        result = service.create_log(
            user_id=current_user_id,
            habit_id=habit_id,
            scheduled_date=scheduled_date,
            status=status,
        )
        return {
            "success": True,
            "message": "Habit log created successfully",
            "habit_log": result["log"],
            "consistency_score": result["consistency_score"],
        }
    except LookupError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    finally:
        db.close()


@app.get("/analytics/weekly")
def get_weekly_analytics(
    user_id: int,
    current_user_id: int = Depends(get_current_user_id),
):
    verify_user_access(user_id, current_user_id)
    db = get_db()
    try:
        service = AnalyticsService(db)
        return service.get_weekly_analytics(current_user_id)
    except Exception as e:
        db.rollback()
        print("WEEKLY ANALYTICS ERROR:", repr(e))
        raise HTTPException(status_code=500, detail="خطا در دریافت آمار هفتگی.")
    finally:
        db.close()


@app.put("/send-sleep-time")
def send_sleep_time(
    user_id: int,
    data: SleepTimeRequest,
    current_user_id: int = Depends(get_current_user_id),
):
    verify_user_access(user_id, current_user_id)
    db = get_db()
    try:
        with db.cursor() as cur:
            cur.execute(
                """
                INSERT INTO user_preferences (user_id, wake_up_time, sleep_time, updated_at)
                VALUES (%s, %s, %s, CURRENT_TIMESTAMP)
                ON CONFLICT (user_id)
                DO UPDATE SET
                    wake_up_time = EXCLUDED.wake_up_time,
                    sleep_time = EXCLUDED.sleep_time,
                    updated_at = CURRENT_TIMESTAMP
                RETURNING user_id, wake_up_time, sleep_time;
                """,
                (current_user_id, data.wake_up_time, data.sleep_time),
            )
            result = cur.fetchone()
        db.commit()
        return {
            "success": True,
            "message": "Sleep preferences saved successfully",
            "data": {
                "user_id": result[0],
                "wake_up_time": result[1].strftime("%H:%M"),
                "sleep_time": result[2].strftime("%H:%M"),
            },
        }
    except Exception as e:
        db.rollback()
        print(f"Error saving sleep preferences: {e}")
        raise HTTPException(status_code=500, detail="Could not save sleep preferences")
    finally:
        db.close()
