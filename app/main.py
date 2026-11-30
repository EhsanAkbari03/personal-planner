import os
import re
import traceback
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal

import jwt
from fastapi import Depends, FastAPI, File, HTTPException, UploadFile
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from app.database.connection import get_db
from app.llm2 import chat_with_llm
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

security = HTTPBearer(auto_error=False)
EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
ALLOWED_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}
MAX_IMAGE_SIZE_BYTES = 5 * 1024 * 1024  # 5 MB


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
    clean = (email or "").strip()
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
        raise HTTPException(
            status_code=400,
            detail="رمز عبور باید حداقل ۸ کاراکتر باشد.",
        )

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
        raise HTTPException(
            status_code=400,
            detail="رمز عبور جدید باید حداقل ۸ کاراکتر باشد.",
        )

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
    print("========== CHAT START ==========")
    try:
        response = chat_with_llm(user_message, current_user_id)
        print("LLM response received!")
        return response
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
                    "category": getattr(t, "category", None),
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
        # بررسی مالکیت تسک برای جلوگیری از ویرایش تسک کاربران دیگر
        with db.cursor() as cursor:
            cursor.execute("SELECT user_id FROM tasks WHERE id = %s;", (task_id,))
            row = cursor.fetchone()
            if not row:
                raise HTTPException(status_code=404, detail="برنامه مورد نظر یافت نشد.")
            if row[0] != current_user_id:
                raise HTTPException(
                    status_code=403,
                    detail="شما مجاز به ویرایش این برنامه نیستید.",
                )

        success = task_service.update_task(
            task_id=task_id,
            title=payload.title,
            description=payload.description,
            status=payload.status,
            start_at=payload.start_at,
        )

        if success and (payload.end_at or payload.category):
            with db.cursor() as cursor:
                if payload.end_at and payload.category:
                    cursor.execute(
                        "UPDATE tasks SET end_at = %s, category = %s WHERE id = %s AND user_id = %s;",
                        (payload.end_at, payload.category, task_id, current_user_id),
                    )
                elif payload.end_at:
                    cursor.execute(
                        "UPDATE tasks SET end_at = %s WHERE id = %s AND user_id = %s;",
                        (payload.end_at, task_id, current_user_id),
                    )
                elif payload.category:
                    cursor.execute(
                        "UPDATE tasks SET category = %s WHERE id = %s AND user_id = %s;",
                        (payload.category, task_id, current_user_id),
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

        # آپدیت خودکار تاریخ آخرین ورود و روزهای فعال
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

        # دریافت اطلاعات کامل عادت‌ها شامل مدت‌زمان دقیق و نوع تکرار
        with db.cursor() as cursor:
            query = """
                SELECT id, title, streak_count,
                       (last_completed_date = CURRENT_DATE) AS is_completed_today,
                       weekdays, reminder_time, checkin_time,
                       estimated_duration_minutes, frequency_type,
                       day_of_month, description, category
                FROM habits
                WHERE user_id = %s
                  AND COALESCE(active, TRUE) = TRUE
                  AND COALESCE(is_active, TRUE) = TRUE;
            """
            cursor.execute(query, (current_user_id,))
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
                    "category": r[11],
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
            "habits": habits,
        }
    finally:
        db.close()


@app.post("/change-password")
def change_password(
    payload: ChangePasswordRequest,
    current_user_id: int = Depends(get_current_user_id),
):
    verify_user_access(payload.user_id, current_user_id)
    if len(payload.new_password) < 8:
        raise HTTPException(
            status_code=400,
            detail="رمز عبور جدید باید حداقل ۸ کاراکتر باشد.",
        )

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
        return {
            "success": True,
            "message": "عادت با موفقیت تکمیل شد.",
        }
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


# =========================================================================
# 🖼️ آپلود ایمن تصویر پروفایل
# =========================================================================
UPLOAD_DIR = "uploads/profiles"
os.makedirs(UPLOAD_DIR, exist_ok=True)
app.mount("/uploads", StaticFiles(directory="uploads"), name="uploads")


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

    user_service = UserService()
    db = user_service.repository.db

    try:
        file_name = f"user_{current_user_id}.{ext}"
        file_path = os.path.join(UPLOAD_DIR, file_name)

        with open(file_path, "wb") as buffer:
            buffer.write(content)

        image_url = f"https://esiiiiiiipalang.shop/uploads/profiles/{file_name}"

        with db.cursor() as cursor:
            cursor.execute(
                """
                UPDATE users
                SET profile_image_uri = %s
                WHERE id = %s;
                """,
                (image_url, current_user_id),
            )
        db.commit()

        return {"success": True, "message": "عکس با موفقیت آپلود شد"}
    except HTTPException:
        raise
    except Exception as e:
        db.rollback()
        print(f"Error uploading profile image: {e}")
        raise HTTPException(status_code=500, detail="خطا در آپلود تصویر پروفایل.")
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
                INSERT INTO user_preferences (
                    user_id,
                    wake_up_time,
                    sleep_time,
                    updated_at
                )
                VALUES (%s, %s, %s, CURRENT_TIMESTAMP)
                ON CONFLICT (user_id)
                DO UPDATE SET
                    wake_up_time = EXCLUDED.wake_up_time,
                    sleep_time = EXCLUDED.sleep_time,
                    updated_at = CURRENT_TIMESTAMP
                RETURNING
                    user_id,
                    wake_up_time,
                    sleep_time;
                """,
                (
                    current_user_id,
                    data.wake_up_time,
                    data.sleep_time,
                ),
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
