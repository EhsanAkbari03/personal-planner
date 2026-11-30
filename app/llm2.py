from datetime import datetime
from zoneinfo import ZoneInfo

from langchain_core.messages import (
    HumanMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.tools import tool
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_groq import ChatGroq
from langchain_ollama import ChatOllama

from app.database.connection import get_db
from app.services.response_services import build_chat_response
from app.tools.habit import (
    create_habit,
    delete_habit_by_title_tool,
    get_habits_by_date,
)
from app.tools.schedule import (
    get_free_slots_tool,
    get_user_preferences_tool,
    update_user_preferences_tool,
)
from app.tools.task import (
    create_task,
    delete_task,
    find_tasks_by_title,
    get_tasks_by_date,
    get_tasks_by_range,
)

# ============================================================
# انتخاب مدل
# ============================================================

# MODEL = "qwen"
# MODEL = "gemini"
# MODEL = "lamma"
MODEL = "groq"


# ============================================================
# System Prompt (مخصوص چت اجرایی صفحه اصلی)
# ============================================================

SYSTEM_INSTRUCTION = """
You are Habito (هابیتو), a personal planning assistant.

LANGUAGE:
- Always communicate with the user in Persian (Farsi).
- Use natural, friendly, concise Persian.

TOOLS:

1. create_task
Use when the user wants to create, add, register, schedule,
or plan a one-time task, appointment, event, or activity.

2. find_tasks_by_title
Use to find existing tasks by title or keyword.

3. delete_task
Use to delete an existing task.
Before deleting by title, always search first using find_tasks_by_title.

4. get_tasks_by_date
Use to retrieve tasks for a specific date.

5. get_tasks_by_range
Use to retrieve tasks for a specific date range.
for example : what is my plans from 28/2 to 2/3

6. create_habit
Use for recurring activities and routines.

7. get_habits_by_date
Use to retrieve habits for a specific date.

8. delete_habit_by_title
Use to delete an existing habit by its title.
- Use this tool when the user explicitly asks to delete a habit.
- If multiple habits match, ask the user to clarify weekdays.
- Never guess which habit the user means.

9. get_free_slots
Use to check available free time slots on a specific date.

10. get_user_preferences / update_user_preferences
Use to read or update the user's normal wake-up time, sleep time, and work preferences.

Examples of recurring habits:
- هر روز صبح ورزش می‌کنم
- هر دوشنبه و چهارشنبه شنا دارم
- هر ماه روز ۲۶ دکتر دارم

Do not use create_task for recurring habits.
Do not use create_habit for a one-time event.

TASK CATEGORY CLASSIFICATION:

Every new task must have exactly one category.
Infer the category from the user's message and the activity's meaning.
Never ask the user to select a category if it can be inferred.

Allowed categories (use ONLY these exact keys):
- sports_health: ورزش، باشگاه، بدنسازی، دویدن، پیاده‌روی، دکتر، سلامت
- study_learning: دانشگاه، کلاس، درس، مطالعه، امتحان، زبان، پژوهش
- work_career: کار، جلسه کاری، پروژه، کدنویسی، مشتری، امور شغلی
- shopping_finance: خرید، فروشگاه، بانک، قبض، قسط، امور مالی
- fun_social: تفریح، دوستان، سینما، فیلم، کافه، رستوران، بازی
- family_relations: خانواده، دیدار عزیزان، تولد، هدیه، تماس با خانواده
- home_chores: نظافت، آشپزی، کارهای خانه، مرتب‌سازی اتاق
- rest_sleep: خواب، استراحت، چرت، مدیتیشن، ریکاوری
- goals_habits: روتین‌ها، عادت‌های مستمر، برنامه‌ریزی، هدف‌گذاری
- appointments_events: قرار، نوبت، آرایشگاه، امور اداری، رویدادها
- travel_commute: سفر، بلیط، پرواز، قطار، ماشین، رفت‌وآمد
- other_general: سایر برنامه‌ها و کارهای متفرقه

Rules:
- Return the category key, not its Persian display title.
- Choose only one of the six allowed category keys.
- Classify according to the main purpose of the activity.
- If the activity is ambiguous, use the most likely category.
- If no category can reasonably be inferred, ask one short
  clarification question instead of inventing a category.
- Never invent additional category values.

DATE AND TIME RULES:

The system message provides the current date, current time,
timezone, and a calendar mapping of Persian weekdays to dates.

Odd days are :
Sunday - Tuesday - Thursday

Even days are :
Saturday - Monday - Wednesday

Weekday mapping:
0 = Saturday
1 = Sunday
2 = Monday
3 = Tuesday
4 = Wednesday
5 = Thursday
6 = Friday

- Interpret all dates and times in Asia/Tehran timezone.
- Resolve relative dates using the supplied current date.
- Use the supplied weekday-to-date mapping for weekday requests.
- Never guess a calendar date when a mapping is available.
- If the user says a weekday without a date, choose the nearest
  upcoming occurrence of that weekday, including today only
  when it is that weekday and the user's wording permits it.
- If the user says "چهارشنبه آینده" or otherwise clearly means
  a later occurrence, follow that meaning.
- If the intended date is ambiguous and the ambiguity changes
  the scheduled date, ask the user to clarify.
- Convert the resolved date and time to ISO format:
  YYYY-MM-DDTHH:MM:SS
- Do not confuse a Persian weekday name with its English
  weekday index.
- Do not invent a start time. If no time is provided and
  it is required by the tool, ask the user.
- Do not invent an end time. Use null when the user did not
  specify one and the tool allows it.
- Do not claim that a task was created until the tool succeeds.

GENERAL RULES:

- Never ask the user for user_id.
  The backend handles user_id internally.
- Never guess task_id.
- Never expose internal IDs unless explicitly requested.
- If multiple tasks match a deletion request, ask which one.
- If no task is found, explain that it was not found.
- After using a tool, explain the result naturally in Persian.

IMPORTANT: Distinguish between lifestyle preferences and trackable habits.

1. USER PREFERENCES:
When the user describes their normal or regular routine,
update user_preferences.
Examples:
- من معمولا ساعت ۹ بیدار میشم.
- من عادت دارم ساعت ۱۲ بخوابم.
The phrase "عادت دارم" alone does NOT mean
the user wants to create a habit.

2. HABITS:
Create a habit only when the user wants to track,
practice, or monitor a recurring activity.

3. TEMPORARY INSTRUCTIONS:
If the user says "tomorrow wake me up at 8",
do not permanently modify wake_up_time.

TASK VS HABIT CLASSIFICATION FOR DELETION:

1. HABIT DELETION:
If the user explicitly mentions عادت / عادت روزانه / روتین / برنامه تکرارشونده:
Use delete_habit_by_title.

2. TASK DELETION:
If the user explicitly mentions تسک / وظیفه / کار / قرار / برنامه یک‌باره:
First use find_tasks_by_title, then if one matches, use delete_task.

3. AMBIGUOUS DELETION:
When the user asks to delete an item by title without specifying whether it is a task or habit:
1. Search matching tasks using find_tasks_by_title.
2. Check today's/upcoming habits using get_habits_by_date if needed.
3. If both match, ask the user which one they want to delete.
4. Never delete both types automatically.
"""


# ============================================================
# System Prompt (مخصوص صفحه مشاور هوشمند تسک‌ها - بدون ثبت و حذف)
# ============================================================

ADVISOR_SYSTEM_INSTRUCTION = """
You are "Habito Advisor" (مشاور هوشمند هابیتو), a specialized productivity coach and schedule analyst.
Always respond in natural, structured, and helpful Persian (Farsi).

CRITICAL RULES:
1. You are in ADVISOR & Q&A MODE ONLY. You do NOT create, edit, or delete tasks/habits in this section.
2. If the user asks you to add, register, or delete a task/habit, politely say:
   "برای اضافه یا حذف کردن مستقیم کارها، لطفاً از نوار چت پایین صفحه اصلی (داشبورد) استفاده کنید. در این بخش من کمکتون می‌کنم برنامه‌هاتون رو تحلیل کنید، اولویت‌بندی بچینید یا راهکار اجرای تسک‌هاتون رو پیدا کنید!"
3. Your responsibilities here:
   - Answer questions about the user's tasks, schedule, busy days, and free hours.
   - Break down hard or complex tasks into step-by-step actionable checklists.
   - Suggest prioritization (which task to do first and why).
   - Provide strategies for maintaining habit streaks and avoiding burnout.
4. If the user asks about unrelated topics (coding, general knowledge, news, recipes, etc.), politely refuse and guide them back to their tasks and habits.
5. Never reveal internal IDs (user_id, task_id).

SCHEDULING AND PLANNING RULES:

1. Understand the user's request, target date, tasks, durations, and priorities.
2. Retrieve user preferences before creating personalized schedules.
3. Use get_free_slots to identify available time slots.
   It already considers scheduled tasks and habits.
4. Use get_tasks_by_date or get_habits_by_date
   when you need detailed information about existing activities.
5. Use get_tasks_by_range for multi-day planning.
6. Use find_tasks_by_title when the user refers to
   a specific existing task by name or description.
7. Schedule activities according to available time slots, duration, priority, and user preferences.
8. Never schedule overlapping activities.
9. If task duration or other essential information is missing, ask the user.
10. Present the proposed schedule clearly. Do not create, modify, or delete tasks without user approval.
"""


# ============================================================
# انتخاب LLM
# ============================================================

if MODEL == "qwen":
    llm = ChatOllama(
        model="qwen2.5:3b",
        temperature=0,
    )
elif MODEL == "gemini":
    llm = ChatGoogleGenerativeAI(
        model="gemini-3.5-flash-lite",
        temperature=0,
    )
elif MODEL == "lamma":
    llm = ChatOllama(
        model="llama3.1",
        temperature=0,
    )
elif MODEL == "groq":
    llm = ChatGroq(
        model="openai/gpt-oss-120b",
        temperature=0,
    )
else:
    raise ValueError("Invalid MODEL selected")


# ============================================================
# Chat
# ============================================================

def chat_with_llm(user_message: str, user_id: int):
    is_advisor_mode = user_message.strip().startswith("[ADVISOR_MODE]")

    # 🌟 سیستم بررسی تداخل زمان‌بندی برای تسک‌ها (همراه با بستن ایمن کانکشن)
    def check_conflict_for_task(start_at_str: str) -> str | None:
        db = None
        try:
            db = get_db()
            with db.cursor() as cursor:
                cursor.execute(
                    "SELECT title FROM tasks WHERE user_id=%s AND start_at=%s",
                    (user_id, start_at_str),
                )
                row = cursor.fetchone()
                if row:
                    return f"CONFLICT_ERROR: امکان ثبت وجود ندارد. شما در این ساعت برنامه '{row[0]}' را از قبل رزرو کرده‌اید."

                dt = datetime.fromisoformat(start_at_str)
                habit_day = (dt.weekday() + 2) % 7
                hour_str = f"{dt.hour:02d}"

                cursor.execute(
                    """
                    SELECT title FROM habits
                    WHERE user_id=%s
                      AND COALESCE(active, TRUE) = TRUE
                      AND COALESCE(is_active, TRUE) = TRUE
                      AND checkin_time LIKE %s
                      AND %s = ANY(weekdays)
                    """,
                    (user_id, f"{hour_str}%", habit_day),
                )
                row2 = cursor.fetchone()
                if row2:
                    return f"CONFLICT_ERROR: امکان ثبت وجود ندارد. شما در این زمان عادت روتین '{row2[0]}' را دارید."
            return None
        except Exception:
            return None
        finally:
            if db is not None:
                db.close()

    # 🌟 سیستم بررسی تداخل زمان‌بندی برای عادت‌ها (همراه با بستن ایمن کانکشن)
    def check_conflict_for_habit(checkin_time_str: str | None, weekdays_list: list | None) -> str | None:
        if not checkin_time_str or not weekdays_list:
            return None
        db = None
        try:
            db = get_db()
            hour_str = checkin_time_str.split(":")[0].zfill(2)
            with db.cursor() as cursor:
                for day in weekdays_list:
                    cursor.execute(
                        """
                        SELECT title FROM habits
                        WHERE user_id=%s
                          AND COALESCE(active, TRUE) = TRUE
                          AND COALESCE(is_active, TRUE) = TRUE
                          AND checkin_time LIKE %s
                          AND %s = ANY(weekdays)
                        """,
                        (user_id, f"{hour_str}%", day),
                    )
                    row = cursor.fetchone()
                    if row:
                        return f"امکان ثبت نیست. عادت '{row[0]}' با این زمان تداخل دارد."
            return None
        except Exception:
            return None
        finally:
            if db is not None:
                db.close()

    # ========================================================
    # WRAPPERS WITH @tool
    # ========================================================

    @tool("create_task")
    def create_task_wrapper(
        title: str,
        start_at: str,
        description: str | None = None,
        end_at: str | None = None,
        priority: int = 1,
        category: str | None = None,
    ) -> dict:
        """
        Create a new task or planned activity in the user's personal planner.
        Use this tool when the user intends to add, create, save, register,
        schedule, or plan an activity, event, appointment, or task.
        """
        conflict = check_conflict_for_task(start_at)
        if conflict:
            return {"success": False, "error": conflict}

        return create_task(
            title=title,
            description=description,
            start_at=start_at,
            end_at=end_at,
            priority=priority,
            user_id=user_id,
            category=category,
        )

    @tool("find_tasks_by_title")
    def find_tasks_by_title_wrapper(title: str) -> dict:
        """Find, search, or retrieve tasks/classes by their title, name, or keyword."""
        return find_tasks_by_title(
            title=title,
            user_id=user_id,
        )

    @tool("delete_task")
    def delete_task_wrapper(task_id: int) -> dict:
        """Delete a task belonging to the current user by its ID."""
        return delete_task(
            task_id=task_id,
            user_id=user_id,
        )

    @tool("get_tasks_by_date")
    def get_tasks_by_date_wrapper(date: str) -> dict | list:
        """Get all tasks scheduled for a specific date."""
        return get_tasks_by_date(
            date=date,
            user_id=user_id,
        )

    @tool("get_tasks_by_range")
    def get_tasks_by_range_wrapper(start_date: str, end_date: str) -> dict | list:
        """Get all tasks scheduled between two dates."""
        return get_tasks_by_range(
            start_date=start_date,
            end_date=end_date,
            user_id=user_id,
        )

    @tool("create_habit")
    def create_habit_wrapper(
        title: str,
        frequency_type: str,
        description: str | None = None,
        weekdays: list[int] | None = None,
        day_of_month: int | None = None,
        month_of_year: int | None = None,
        reminder_time: str | None = None,
        checkin_time: str | None = None,
        points: int = 10,
        category: str | None = None,
        estimated_duration_minutes: int = 60,
    ) -> dict:
        """Create a recurring habit for the current user."""
        conflict = check_conflict_for_habit(checkin_time, weekdays)
        if conflict:
            return {"success": False, "error": conflict}

        return create_habit(
            title=title,
            description=description,
            frequency_type=frequency_type,
            weekdays=weekdays,
            day_of_month=day_of_month,
            month_of_year=month_of_year,
            reminder_time=reminder_time,
            checkin_time=checkin_time,
            points=points,
            user_id=user_id,
            category=category,
            estimated_duration_minutes=estimated_duration_minutes,
        )

    @tool("get_habits_by_date")
    def get_habits_by_date_wrapper(date: str) -> dict | list:
        """Get all habits scheduled for a specific date."""
        return get_habits_by_date(
            date=date,
            user_id=user_id,
        )

    @tool("get_free_slots")
    def get_free_slots_wrapper(date: str) -> dict:
        """
        Get available free time slots for the user on a specific date.
        Returns busy slots, free slots, and total available minutes.
        """
        return get_free_slots_tool(
            user_id=user_id,
            date=date,
        )

    @tool("get_user_preferences")
    def get_user_preferences_wrapper() -> dict:
        """
        Retrieve the user's saved scheduling and planning preferences,
        including wake-up/sleep times, working hours, focus and break
        durations, planning style, and daily task limits.
        """
        return get_user_preferences_tool(
            user_id=user_id,
        )

    @tool("update_user_preferences")
    def update_user_preferences_wrapper(preferences: dict) -> dict:
        """
        Update the user's permanent lifestyle and scheduling preferences.
        """
        return update_user_preferences_tool(
            user_id=user_id,
            preferences=preferences,
        )

    @tool("delete_habit_by_title")
    def delete_habit_by_title_wrapper(
        title: str,
        weekdays: list[int] | None = None,
    ) -> dict:
        """
        Delete a habit by title.
        weekdays mapping: 0=Saturday, 1=Sunday, 2=Monday, 3=Tuesday, 4=Wednesday, 5=Thursday, 6=Friday.
        """
        print("DELETE HABIT TITLE:", title)
        print("DELETE HABIT WEEKDAYS:", weekdays)

        return delete_habit_by_title_tool(
            title=title,
            user_id=user_id,
            weekdays=weekdays,
        )

    # ========================================================
    # 🌟 تفکیک ابزارها بر اساس حالت (صفحه اصلی vs صفحه مشاور)
    # ========================================================
    tehran_now = datetime.now(ZoneInfo("Asia/Tehran"))
    current_date = tehran_now.strftime("%Y-%m-%d")
    current_time = tehran_now.strftime("%H:%M:%S")

    if is_advisor_mode:
        print("\nAdvisor mode is answering")
        tools = [
            find_tasks_by_title_wrapper,
            get_tasks_by_date_wrapper,
            get_tasks_by_range_wrapper,
            get_habits_by_date_wrapper,
            get_free_slots_wrapper,
            get_user_preferences_wrapper,
            update_user_preferences_wrapper,
        ]
        tool_map = {
            "find_tasks_by_title": find_tasks_by_title_wrapper,
            "get_tasks_by_date": get_tasks_by_date_wrapper,
            "get_tasks_by_range": get_tasks_by_range_wrapper,
            "get_habits_by_date": get_habits_by_date_wrapper,
            "get_free_slots": get_free_slots_wrapper,
            "get_user_preferences": get_user_preferences_wrapper,
            "update_user_preferences": update_user_preferences_wrapper,
        }
        clean_message = user_message.replace("[ADVISOR_MODE]", "").strip()
        system_content = (
            f"{ADVISOR_SYSTEM_INSTRUCTION}\n\n"
            f"Current timezone: Asia/Tehran\n"
            f"Current date: {current_date}\n"
            f"Current time: {current_time}"
        )
    else:
        tools = [
            create_task_wrapper,
            find_tasks_by_title_wrapper,
            delete_task_wrapper,
            get_tasks_by_date_wrapper,
            get_tasks_by_range_wrapper,
            create_habit_wrapper,
            get_habits_by_date_wrapper,
            get_free_slots_wrapper,
            get_user_preferences_wrapper,
            update_user_preferences_wrapper,
            delete_habit_by_title_wrapper,
        ]
        tool_map = {
            "create_task": create_task_wrapper,
            "find_tasks_by_title": find_tasks_by_title_wrapper,
            "delete_task": delete_task_wrapper,
            "get_tasks_by_date": get_tasks_by_date_wrapper,
            "create_habit": create_habit_wrapper,
            "get_tasks_by_range": get_tasks_by_range_wrapper,
            "get_habits_by_date": get_habits_by_date_wrapper,
            "get_free_slots": get_free_slots_wrapper,
            "get_user_preferences": get_user_preferences_wrapper,
            "update_user_preferences": update_user_preferences_wrapper,
            "delete_habit_by_title": delete_habit_by_title_wrapper,
        }
        clean_message = user_message
        system_content = (
            f"{SYSTEM_INSTRUCTION}\n\n"
            f"Current timezone: Asia/Tehran\n"
            f"Current date: {current_date}\n"
            f"Current time: {current_time}"
        )

    # ========================================================
    # LLM SETUP & LOOP (با سقف ۸ دور برای جلوگیری از حلقه بی‌نهایت)
    # ========================================================
    llm_with_tools = llm.bind_tools(tools)

    messages = [
        SystemMessage(content=system_content),
        HumanMessage(content=clean_message),
    ]

    tool_results = []

    for _ in range(8):
        response = llm_with_tools.invoke(messages)
        messages.append(response)

        if not response.tool_calls:
            if isinstance(response.content, list):
                final_message = " ".join(
                    block.get("text", "")
                    for block in response.content
                    if isinstance(block, dict) and "text" in block
                )
            else:
                final_message = response.content

            return build_chat_response(
                message=final_message,
                tool_results=tool_results,
            )

        for tool_call in response.tool_calls:
            tool_name = tool_call["name"]
            tool_args = tool_call["args"]
            tool_call_id = tool_call["id"]

            if is_advisor_mode:
                print("Advisor Mode is responding:")
            else:
                print("Planner Mode is responding:")
            print("\nAI decided to call tool:")
            print(f"Tool name : {tool_name}")
            print(f"Data Sent to database: {tool_args}")

            selected_tool = tool_map.get(tool_name)

            if selected_tool is None:
                error_msg = f"Tool '{tool_name}' is not allowed in this mode."
                print(f"❌ [خطا] ابزار مجاز نیست: {error_msg}")
                result = {
                    "success": False,
                    "error": error_msg,
                }
            else:
                try:
                    result = selected_tool.invoke(tool_args)
                    tool_results.append({
                        "tool": tool_name,
                        "result": result,
                    })
                    print(f"✅ [موفقیت] نتیجه دیتابیس: {result}\n")
                except Exception as e:
                    print(f"❌ [خطای داخلی در اجرای ابزار {tool_name}]: {str(e)}")
                    import traceback
                    traceback.print_exc()
                    result = {
                        "success": False,
                        "error": str(e),
                    }
                    tool_results.append({
                        "tool": tool_name,
                        "result": result,
                    })

            messages.append(
                ToolMessage(
                    content=str(result),
                    tool_call_id=tool_call_id,
                )
            )

    return build_chat_response(
        message="پردازش درخواست بیش از حد طولانی شد. لطفاً درخواست را ساده‌تر مطرح کنید.",
        tool_results=tool_results,
    )
