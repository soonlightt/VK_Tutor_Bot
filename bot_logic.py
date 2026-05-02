import datetime
import os
import random
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Set

import pytz
import vk_api
from openai import OpenAI
from vk_api.longpoll import VkEventType, VkLongPoll

from db_manager import SupabaseManager


class TutorBot:
    ACK_ONLY_TEXTS = {
        "спасибо", "спс", "спасибо большое", "благодарю", "понял", "поняла", "понятно",
        "ясно", "ок", "оки", "оки доки", "окей", "оке", "хорошо", "договорились",
        "угу", "ага", "жду", "принято",
    }

    GREETING_MARKERS = (
        "привет", "приветик", "здравствуй", "здравствуйте", "доброе утро",
        "добрый день", "добрый вечер", "доброй ночи",
    )

    BANNED_AI_PHRASES = (
        "если будут вопросы", "обращайся", "рад помочь", "всегда на связи",
        "с удовольствием", "прошу прощения", "я сверюсь", "сейчас уточню и сообщу",
    )

    MEDIA_TYPES_TO_BLOCK = {
        "photo", "doc", "video", "audio", "audiomsg", "sticker", "graffiti",
        "wall", "wall_reply", "gift", "story", "video_message",
    }

    PRIMARY_TO_SECONDARY = {
        1: 6, 2: 11, 3: 17, 4: 22, 5: 27, 6: 34, 7: 40, 8: 46, 9: 52, 10: 58, 11: 64,
        12: 70, 13: 72, 14: 74, 15: 76, 16: 78, 17: 80, 18: 82, 19: 84, 20: 86, 21: 88,
        22: 90, 23: 92, 24: 94, 25: 95, 26: 96, 27: 97, 28: 98, 29: 99, 30: 100,
        31: 100, 32: 100,
    }

    EXAM_TOPIC_MAP = {
        1: "планиметрия", 2: "векторы", 3: "стереометрия первой части", 4: "вероятность",
        5: "сложная вероятность", 6: "уравнения", 7: "вычисления", 8: "производная",
        9: "прикладные задачи", 10: "текстовые задачи", 11: "графики функций",
        12: "исследование функций", 13: "уравнения второй части", 14: "стереометрия",
        15: "неравенства", 16: "экономика", 17: "планиметрия", 18: "параметры",
        19: "числа и их свойства",
    }

    TOPIC_KEYWORDS = {
        "параметр": "параметры",
        "эконом": "экономика",
        "стереом": "стереометрия",
        "числ": "числа и их свойства",
        "неравен": "неравенства",
        "планиметр": "планиметрия",
        "вектор": "векторы",
        "вероят": "вероятность",
        "график": "графики функций",
        "производн": "производная",
        "тригоном": "тригонометрия",
        "уравнен": "уравнения",
    }

    MONTH_ALIASES = {
        "октябрь": "Октябрьский",
        "октябрьский": "Октябрьский",
        "ноябрь": "Ноябрьский",
        "ноябрьский": "Ноябрьский",
        "декабрь": "Декабрьский",
        "декабрьский": "Декабрьский",
        "январь": "Январский",
        "январский": "Январский",
        "февраль": "Февральский",
        "февральский": "Февральский",
        "март": "Мартовский",
        "мартовский": "Мартовский",
        "апрель": "Апрельский",
        "апрельский": "Апрельский",
        "май": "Майский",
        "майский": "Майский",
    }

    WEEKLY_CONTACT_ALLOWED = {"контакт есть"}

    def __init__(self, vk_token: str, ai_token: str, base_url: str, db_url: str, db_key: str):
        self.client = OpenAI(api_key=ai_token, base_url=base_url)
        self.model_name = os.getenv("AI_MODEL", "gpt-4o-mini")

        self.vk_session = vk_api.VkApi(token=vk_token)
        self.vk = self.vk_session.get_api()
        self.longpoll = VkLongPoll(self.vk_session)

        self.db = SupabaseManager(db_url, db_key)
        self.base_dir = Path(__file__).resolve().parent

        self.allowed_users: List[int] = []
        self.message_buffer: Dict[int, List[str]] = {}
        self.processing_users: Set[int] = set()
        self.buffer_lock = threading.Lock()

        self.knowledge_base = ""
        self.reglament = ""
        self.school_architecture = ""

        self.last_bot_reply_ts: Dict[int, float] = {}
        self.blocked_after_media_until: Dict[int, float] = {}

        self.weekly_queue: List[Dict[str, Any]] = []
        self.weekly_queue_week_key: Optional[str] = None
        self.weekly_lock = threading.Lock()

        self.reply_delay_min = 200
        self.reply_delay_max = 300
        self.typing_delay_min = 6
        self.typing_delay_max = 12

        self.load_data()
        threading.Thread(target=self.weekly_sender, daemon=True).start()

    def primary_to_secondary(self, primary_score: int) -> Optional[int]:
        return self.PRIMARY_TO_SECONDARY.get(primary_score)

    def has_blocking_attachments(self, event: Any) -> bool:
        try:
            if not getattr(event, "attachments", None):
                return False
            return any(value in self.MEDIA_TYPES_TO_BLOCK for value in event.attachments.values())
        except Exception:
            return False

    def load_data(self) -> None:
        paths = {
            "students": self.base_dir / "students.txt",
            "rules": self.base_dir / "rules.txt",
            "reglament": self.base_dir / "reglament.txt",
            "architecture": self.base_dir / "school_architecture.txt",
        }

        try:
            with paths["students"].open("r", encoding="utf-8") as file:
                self.allowed_users = [int(line.strip()) for line in file if line.strip().isdigit()]
        except Exception:
            self.allowed_users = []

        try:
            with paths["rules"].open("r", encoding="utf-8") as file:
                self.knowledge_base = file.read().strip()
        except Exception:
            self.knowledge_base = "Правила общения не найдены"

        try:
            with paths["reglament"].open("r", encoding="utf-8") as file:
                self.reglament = file.read().strip()
        except Exception:
            self.reglament = "Регламент не найден"

        try:
            with paths["architecture"].open("r", encoding="utf-8") as file:
                self.school_architecture = file.read().strip()
        except Exception:
            self.school_architecture = "Архитектура платформы не найдена"

    @staticmethod
    def normalize_text(text: str) -> str:
        return re.sub(r"\s+", " ", (text or "").strip())

    @staticmethod
    def normalize_status(text: Optional[str]) -> str:
        return (text or "").strip().lower()

    def has_only_ack(self, text: str) -> bool:
        cleaned = re.sub(r"[^\w\s]", "", (text or "").lower()).strip()
        return cleaned in self.ACK_ONLY_TEXTS

    def user_greeted(self, text: str) -> bool:
        lowered = (text or "").lower()
        return any(marker in lowered for marker in self.GREETING_MARKERS)

    def looks_robotic(self, text: str) -> bool:
        lowered = (text or "").lower()
        if any(phrase in lowered for phrase in self.BANNED_AI_PHRASES):
            return True
        if len(lowered) > 260:
            return True
        return len(re.findall(r"[.!?]", lowered)) > 3

    @staticmethod
    def sanitize_answer(text: str) -> str:
        answer = (text or "").strip()
        answer = answer.replace("—", "-").replace("–", "-")
        answer = answer.replace("**", "").replace("__", "").replace("`", "")
        answer = re.sub(r"\n{3,}", "\n\n", answer)
        answer = re.sub(r"[ \t]+", " ", answer).strip()
        if answer.endswith("."):
            answer = answer[:-1]
        return answer

    @staticmethod
    def extract_update_score(text: str) -> Optional[int]:
        match = re.search(r"\[UPDATE_SCORE:(\d{1,3})\]", text or "")
        if not match:
            return None
        score = int(match.group(1))
        return score if 0 <= score <= 100 else None

    @staticmethod
    def remove_update_marker(text: str) -> str:
        return re.sub(r"\[UPDATE_SCORE:\d{1,3}\]", "", text or "").strip()

    def extract_exam_topics(self, question: str) -> List[str]:
        found: List[str] = []
        numbers = set(int(num) for num in re.findall(r"\b(1[0-9]|[1-9])\b", question or ""))
        for num in sorted(numbers):
            topic = self.EXAM_TOPIC_MAP.get(num)
            if topic:
                found.append(f"{num} - {topic}")
        return found

    def extract_topic_labels(self, text: str) -> List[str]:
        lowered = (text or "").lower()
        labels: List[str] = []

        numbers = [int(num) for num in re.findall(r"\b(1[0-9]|[1-9])\b", lowered)]
        for num in numbers:
            topic = self.EXAM_TOPIC_MAP.get(num)
            if topic and topic not in labels:
                labels.append(topic)

        for key, label in self.TOPIC_KEYWORDS.items():
            if key in lowered and label not in labels:
                labels.append(label)

        return labels

    @staticmethod
    def format_topic_list(labels: List[str]) -> str:
        if not labels:
            return ""
        if len(labels) == 1:
            return labels[0]
        if len(labels) == 2:
            return f"{labels[0]} и {labels[1]}"
        return ", ".join(labels[:-1]) + f" и {labels[-1]}"

    def build_topic_progress_reply(self, question: str) -> Optional[str]:
        lowered = (question or "").lower()
        if "?" in lowered:
            return None

        progress_markers = (
            "начал", "начала", "делаю", "делал", "делала", "доделать", "доделываю",
            "в планах", "потом", "дальше", "иду", "занимаюсь", "прошел", "прошла"
        )
        if not any(marker in lowered for marker in progress_markers):
            return None

        if any(word in lowered for word in ("составь", "составить", "удобно", "дни", "расписание", "план подготовки")):
            return None

        if "в планах" in lowered:
            left, right = lowered.split("в планах", 1)
            now_topics = self.extract_topic_labels(left)
            future_topics = self.extract_topic_labels(right)
            if now_topics and future_topics:
                return self.sanitize_answer(
                    f"Понял, сейчас у тебя {self.format_topic_list(now_topics)}, а дальше в планах {self.format_topic_list(future_topics)}. Нормально идешь"
                )

        topics = self.extract_topic_labels(lowered)
        if topics:
            return self.sanitize_answer(
                f"Понял, сейчас у тебя в работе {self.format_topic_list(topics)}. Нормально идешь"
            )

        return None

    def get_last_user_message(self, history: List[Dict[str, str]]) -> str:
        for msg in reversed(history):
            if msg.get("role") == "user":
                return msg.get("content", "")
        return ""

    def detect_score_info(self, text: str) -> Optional[Dict[str, Any]]:
        lowered = (text or "").lower()

        explicit = re.search(
            r"(\d{1,2})\s*(первичн(?:ых|ый|ые)?|вторичн(?:ых|ый|ые)?|первичка|вторичка)",
            lowered,
        )
        if explicit:
            value = int(explicit.group(1))
            label = explicit.group(2)
            kind = "primary" if "первич" in label else "secondary"
            return {"value": value, "kind": kind, "explicit": True}

        generic = re.search(r"\b(\d{1,2})\s*(балл(?:а|ов)?)\b", lowered)
        if generic and any(word in lowered for word in ("пробник", "результат", "написал", "решил")):
            return {"value": int(generic.group(1)), "kind": "unknown", "explicit": False}

        return None

    def resolve_score_info_from_context(self, question: str, history: List[Dict[str, str]]) -> Optional[Dict[str, Any]]:
        current = self.detect_score_info(question)
        if current:
            return current

        lowered = (question or "").strip().lower()
        clarification_primary = {"первичные", "первичный", "первичка"}
        clarification_secondary = {"вторичные", "вторичный", "вторичка"}

        if lowered not in clarification_primary and lowered not in clarification_secondary:
            return None

        previous_user_text = self.get_last_user_message(history)
        previous_score = self.detect_score_info(previous_user_text)
        if not previous_score:
            return None

        kind = "primary" if lowered in clarification_primary else "secondary"
        return {
            "value": int(previous_score["value"]),
            "kind": kind,
            "explicit": True,
            "from_history": True,
        }

    def detect_last_mock_month(self, text: str) -> Optional[str]:
        lowered = (text or "").lower()
        if "пробник" not in lowered and "вариант" not in lowered:
            return None
        for alias, canonical in self.MONTH_ALIASES.items():
            if alias in lowered:
                return canonical
        return None

    def build_student_context(self, student: Optional[Dict[str, Any]]) -> str:
        if not student:
            return "Профиль ученика в базе пока не найден"
        lines = [
            f"Имя: {student.get('full_name', 'не указано')}",
            f"Входной балл: {student.get('entry_score', 'не указано')}",
            f"Последний балл: {student.get('last_score', 'не указано')}",
            f"Статус плана: {student.get('plan_status', 'не указано')}",
            f"Цель: {student.get('target_score', 'не указано')}",
            f"Класс: {student.get('grade', 'не указано')}",
            f"Предпочтительные дни: {student.get('preferred_days', 'не указано')}",
            f"Последний пробник: {student.get('last_mock_name', student.get('last_mock_month', student.get('last_probnik', 'не указано')))}",
            f"Короткая заметка: {student.get('memory_summary', 'нет')}",
        ]
        return "\n".join(lines)

    def get_relevant_context(self, question: str) -> str:
        q = (question or "").lower()
        hints: List[str] = []

        topics = self.extract_exam_topics(question)
        if topics:
            hints.append(
                "Если ученик пишет номера ЕГЭ, пойми темы точно: " + "; ".join(topics) +
                ". Коротко покажи, что ты понял контекст, но не решай задачи"
            )

        if any(word in q for word in ("план", "планчик", "ботать", "расписание", "успев")):
            hints.append(
                "Если ученик просит план или закончил старый план: похвали, уточни удобные дни и все ли успевалось. Если ученик уже назвал дни, не расписывай план сам - просто скажи, что скоро составишь"
            )

        if any(word in q for word in ("пробник", "балл", "результат", "первич", "вторич")):
            hints.append(
                "Если ученик пишет про результат пробника без уточнения, первичные это или вторичные, сначала коротко уточни это. Не угадывай"
            )
            hints.append(
                "Если ученик прислал результат скрином, фото или любым вложением, не анализируй его и не переводи баллы"
            )

        if any(word in q for word in ("оплат", "доступ", "менеджер", "перенос", "организац")):
            hints.append("По оплате, доступам и всем остальным менеджерским вопросам отправляй к Даше")

        if any(word in q for word in ("ошибка", "не работает", "не открывается", "баг", "лагает", "не грузит")):
            hints.append("По техническим вопросам и багам отправляй в техподдержку")

        if any(word in q for word in ("реши", "решение", "задач", "параметр", "экономическ")):
            hints.append("Ты не решаешь задачи. По решению заданий отправляй в кураторскую поддержку")

        if any(word in q for word in ("запись", "веб", "вебинар", "стрим", "домашк", "дз", "прокачка", "практика", "пробн")):
            hints.append(self.school_architecture[:3500])

        return "\n".join(hints)

    def build_system_prompt(self, student: Optional[Dict[str, Any]], question: str, score_instruction: str = "", last_mock_instruction: str = "") -> str:
        style_mode = random.choice([
            "сухо и коротко, одной фразой",
            "дружелюбно и по делу, 1-2 фразы",
            "тепло, но без лишней милоты, 1-2 фразы",
        ])

        greeting_rule = (
            "Ученик сам поздоровался в текущем сообщении. Коротко поздоровайся в ответ и сразу переходи к сути"
            if self.user_greeted(question)
            else "Ученик в текущем сообщении не поздоровался. Не начинай ответ с приветствия"
        )

        return f"""
Ты - организационный куратор онлайн-школы EXtremum по математике Владислав.
Ты мужчина и от первого лица всегда пишешь в мужском роде.
Твоя зона ответственности: оргвопросы, планы, расписание, доступы, пробники, мотивация.
Учебные задачи ты не решаешь.

{greeting_rule}

Ключевые правила ответа:
- отвечай естественно, как в обычном личном чате
- обычно 1-2 коротких предложения
- если достаточно одного слова, отвечай одним словом
- не ставь точку в конце последнего предложения
- не пиши как оператор поддержки или формальный ассистент
- не используй шаблоны: "если будут вопросы", "обращайся", "рад помочь", "всегда на связи"
- не делай длинных вступлений
- не используй много сленга, мемов или смеха без причины
- не используй Markdown для ссылок; если нужна ссылка, пиши ее обычным URL
- можно максимум 1 эмодзи на сообщение
- зеркаль тон ученика: сухо -> сухо, спокойно -> спокойно, теплее -> немного теплее
- если ученик просто подтвердил сообщение вроде "ок", "понял", "спасибо", развернутый ответ не нужен
- если в сообщении есть вложение любого типа, на него отвечать нельзя
- если результат пробника прислан скрином, фото или другим вложением, не анализируй его
- техподдержка помогает с багами, ошибками и когда что-то не работает
- Даша помогает по оплате, доступам и всем остальным менеджерским вопросам
- не выдумывай устройство платформы и расположение записей, если точно этого не знаешь
- если не уверен в точном ответе по платформе, спокойно скажи, что сейчас точно не подскажешь и уточнишь позже

Дополнительные инструкции по текущему сообщению:
{score_instruction if score_instruction else 'Нет'}
{last_mock_instruction if last_mock_instruction else ''}

Сегодняшний режим ответа: {style_mode}

Профиль ученика:
{self.build_student_context(student)}

Краткая база правил:
{self.knowledge_base}

Релевантные подсказки под текущий вопрос:
{self.get_relevant_context(question) or 'Дополнительных подсказок нет'}
""".strip()

    def call_model(self, messages: List[Dict[str, str]], temperature: float = 0.7) -> str:
        response = self.client.chat.completions.create(
            model=self.model_name,
            messages=messages,
            temperature=temperature,
            frequency_penalty=0.3,
        )
        return response.choices[0].message.content or ""

    def maybe_update_last_mock(self, user_id: int, question: str) -> None:
        month_name = self.detect_last_mock_month(question)
        if month_name:
            self.db.update_last_mock_info(user_id, month_name)

    def ask_ai(self, user_id: int, question: str) -> str:
        try:
            student = self.db.get_student_by_id(user_id)
            history = self.db.get_chat_context(user_id, limit=10)

            self.db.add_message_to_history(user_id, "user", question)
            self.maybe_update_last_mock(user_id, question)

            deterministic_progress_reply = self.build_topic_progress_reply(question)
            if deterministic_progress_reply:
                self.db.add_message_to_history(user_id, "assistant", deterministic_progress_reply)
                return deterministic_progress_reply

            score_info = self.resolve_score_info_from_context(question, history)
            score_instruction = ""
            forced_db_score: Optional[int] = None

            if score_info:
                value = int(score_info["value"])
                kind = score_info["kind"]

                if kind == "primary":
                    secondary = self.primary_to_secondary(value)
                    if secondary is not None:
                        forced_db_score = secondary
                        score_instruction = (
                            f"Ученик сообщил результат пробника: {value} первичных. Это ровно {secondary} вторичных. "
                            f"Не ошибайся в переводе. В конце ответа добавь [UPDATE_SCORE:{secondary}]"
                        )
                elif kind == "secondary":
                    forced_db_score = value
                    score_instruction = (
                        f"Ученик сообщил результат пробника: {value} вторичных. "
                        f"В конце ответа добавь [UPDATE_SCORE:{value}]"
                    )
                else:
                    score_instruction = (
                        "Ученик написал результат, но неясно, первичные это или вторичные. "
                        "Коротко уточни это. Не добавляй [UPDATE_SCORE] и не записывай балл в базу"
                    )

            last_mock_month = self.detect_last_mock_month(question)
            last_mock_instruction = (
                f"Ученик упомянул последний пробник: {last_mock_month}. Учти это в ответе"
                if last_mock_month else ""
            )

            system_prompt = self.build_system_prompt(
                student,
                question,
                score_instruction=score_instruction,
                last_mock_instruction=last_mock_instruction,
            )

            messages: List[Dict[str, str]] = [{"role": "system", "content": system_prompt}]
            messages.extend(history)
            messages.append({"role": "user", "content": question})

            answer = self.sanitize_answer(self.call_model(messages, temperature=0.7))

            if self.looks_robotic(answer):
                rewrite_messages: List[Dict[str, str]] = [
                    {
                        "role": "system",
                        "content": (
                            "Перепиши ответ короче и естественнее. Сохрани смысл, убери шаблоны поддержки, "
                            "не пиши длинно, не ставь точку в конце последнего предложения"
                        ),
                    },
                    {"role": "user", "content": answer},
                ]
                answer = self.sanitize_answer(self.call_model(rewrite_messages, temperature=0.8))

            clean_answer = self.remove_update_marker(answer)
            score_value = forced_db_score if forced_db_score is not None else self.extract_update_score(answer)

            if score_value is not None:
                self.db.update_student_data(user_id, {"last_score": score_value})

            self.db.add_message_to_history(user_id, "assistant", clean_answer)
            return clean_answer or "Понял, сейчас гляну"

        except Exception as exc:
            print(f"[AI] Ошибка при генерации ответа для {user_id}: {exc}")
            return "Сейчас чуть позже уточню"

    def send_reaction(self, peer_id: int, cmid: int, text: str) -> None:
        lowered = (text or "").lower().strip()
        if not lowered:
            return

        stop_words = ("поддерж", "помоги", "не работает", "ошибка", "жалоба", "проблема", "ссылк")
        if any(word in lowered for word in stop_words) or len(lowered) > 30:
            return

        reaction_id = None
        if any(word in lowered for word in ("спасибо", "благодарю", "лучший", "спс", "кайф")):
            reaction_id = 2
        elif any(word in lowered for word in ("ахах", "хаха", "лол", "хд", "xd", "😂")):
            reaction_id = 3
        elif any(word in lowered for word in ("ок", "хорошо", "понял", "договорились", "оке")):
            reaction_id = 1

        if reaction_id is None:
            return

        try:
            self.vk.messages.sendReaction(peer_id=peer_id, cmid=cmid, reaction_id=reaction_id)
        except Exception:
            pass

    def should_skip_auto_reply(self, user_id: int, current_text: str, attachment_types: Set[str]) -> bool:
        if attachment_types:
            self.blocked_after_media_until[user_id] = time.time() + 600
            print(f"[LOG] Найдены вложения {attachment_types}. Без автоответа.")
            return True
        if time.time() < self.blocked_after_media_until.get(user_id, 0):
            print(f"[LOG] У {user_id} активен блок после вложения. Без автоответа.")
            return True
        if not current_text:
            print("[LOG] Пустое сообщение/реакция. Без автоответа.")
            return True
        if self.has_only_ack(current_text):
            print(f"[LOG] Короткое подтверждение '{current_text}'. Без автоответа.")
            return True
        return False

    def was_replied_manually(self, user_id: int) -> bool:
        try:
            history = self.vk.messages.getHistory(peer_id=user_id, count=1)
            items = history.get("items", [])
            if not items or items[0].get("out") != 1:
                return False
            return (time.time() - self.last_bot_reply_ts.get(user_id, 0.0)) > 20
        except Exception as exc:
            print(f"[LOG] Не удалось проверить ручной ответ для {user_id}: {exc}")
            return False

    def process_combined_messages(self, user_id: int) -> None:
        while True:
            time.sleep(random.randint(self.reply_delay_min, self.reply_delay_max))
            with self.buffer_lock:
                messages_list = self.message_buffer.pop(user_id, [])

            if not messages_list:
                with self.buffer_lock:
                    self.processing_users.discard(user_id)
                return

            full_text = "\n".join(msg for msg in messages_list if msg).strip()
            if not full_text:
                with self.buffer_lock:
                    if user_id not in self.message_buffer:
                        self.processing_users.discard(user_id)
                        return
                continue

            if self.was_replied_manually(user_id):
                print(f"[LOG] Для {user_id} найден ручной ответ. Автоответ отменен.")
            else:
                try:
                    self.vk.messages.setActivity(type="typing", peer_id=user_id)
                except Exception:
                    pass

                time.sleep(random.randint(self.typing_delay_min, self.typing_delay_max))

                reply = self.ask_ai(user_id, full_text)
                try:
                    self.vk.messages.send(user_id=user_id, message=reply, random_id=random.getrandbits(31))
                    self.last_bot_reply_ts[user_id] = time.time()
                    print(f"[LOG] Отправлен ответ {user_id}: {reply}")
                except Exception as exc:
                    print(f"[LOG] Ошибка отправки сообщения {user_id}: {exc}")

            with self.buffer_lock:
                if user_id not in self.message_buffer:
                    self.processing_users.discard(user_id)
                    return

    def build_weekly_message(self, student: Dict[str, Any]) -> str:
        plan_status = self.normalize_status(student.get("plan_status"))

        score_part = " И заодно напиши результат последнего пробника во вторичных баллах одним числом, мне для статисики над"

        variants_with_plan = [
            "Привет) Как идет подготовка? Как идет ботание плана?) Если есть ошибки, разбираешь ли их через кураторскую поддержку?" + score_part,
            "Как дела с подготовкой?=) Как успехи с планом? Если где-то ошибаешься, успеваешь разбирать это с кураторами?" + score_part,
            "Как у тебя сейчас с подготовкой? По плану работаешь?? Ошибки в задачках разбираешь с кураторами поддержки?" + score_part,
        ]
        variants_no_plan = [
            "Привет) Как идет подготовка? Если плана нет или он закончился, не надо ли составить его? Если есть ошибки, разбираешь ли их через кураторскую поддержку?" + score_part,
            "Как дела с подготовкой?=) Если нового плана пока нет, не нужен ли он? Если где-то ошибаешься, потом разбираешь это с кураторами?" + score_part,
            "Как у тебя сейчас с подготовкой?)) Если плана нет, не надо ли составить новый, чтоб ботать было удобнее? Ошибки в задачках разбираешь с кураторами поддержки?" + score_part,
        ]
        return random.choice(variants_with_plan if plan_status == "да" else variants_no_plan)

    def build_weekly_schedule_for_day(self, students: List[Dict[str, Any]], day_start: datetime.datetime, day_end: datetime.datetime) -> List[Dict[str, Any]]:
        if not students:
            return []
        pool = students[:]
        random.shuffle(pool)
        total_seconds = max(int((day_end - day_start).total_seconds()) - 60, 1)
        slots = sorted(random.sample(range(total_seconds), k=min(len(pool), total_seconds)))
        schedule = []
        for idx, student in enumerate(pool[:len(slots)]):
            schedule.append({
                "vk_id": int(student["vk_id"]),
                "scheduled_at": day_start + datetime.timedelta(seconds=slots[idx]),
                "message": self.build_weekly_message(student),
                "status": "pending",
            })
        schedule.sort(key=lambda item: item["scheduled_at"])
        return schedule

    def classify_vk_send_error(self, exc: Exception) -> str:
        text = str(exc).lower()
        if any(marker in text for marker in ("privacy", "blacklist", "denied", "cannot send", "access denied")):
            return "Нет доступа к ЛС"
        if any(marker in text for marker in ("deleted", "deactivated", "not found", "invalid user id")):
            return "Аккаунт недоступен"
        return "Ошибка отправки"

    def weekly_sender(self) -> None:
        tz_moscow = pytz.timezone("Europe/Moscow")
        while True:
            try:
                now = datetime.datetime.now(tz_moscow)
                week_key = now.strftime("%G-%V")

                if now.weekday() == 5:
                    day_start = now.replace(hour=9, minute=0, second=0, microsecond=0)
                    day_end = now.replace(hour=21, minute=0, second=0, microsecond=0)

                    with self.weekly_lock:
                        if self.weekly_queue_week_key != week_key and now < day_end:
                            raw_students = self.db.get_students_for_weekly()
                            eligible = [
                                row for row in raw_students
                                if self.normalize_status(row.get("contact_status")) in self.WEEKLY_CONTACT_ALLOWED
                            ]
                            self.weekly_queue = self.build_weekly_schedule_for_day(eligible, day_start, day_end)
                            self.weekly_queue_week_key = week_key
                            print(f"[LOG] Weekly-очередь собрана на неделю {week_key}: {len(self.weekly_queue)} сообщений")

                        if self.weekly_queue_week_key == week_key and self.weekly_queue:
                            pending = [
                                item for item in self.weekly_queue
                                if item["status"] == "pending" and item["scheduled_at"] <= now
                            ]
                            if pending:
                                item = pending[0]
                                try:
                                    self.vk.messages.send(
                                        user_id=item["vk_id"],
                                        message=item["message"],
                                        random_id=random.getrandbits(31),
                                    )
                                    item["status"] = "sent"
                                    self.db.update_contact_status(item["vk_id"], "Контакт есть")
                                    print(f"[LOG] Weekly отправлен {item['vk_id']} в {now.strftime('%H:%M:%S')}")
                                except Exception as exc:
                                    item["status"] = "failed"
                                    new_status = self.classify_vk_send_error(exc)
                                    self.db.update_contact_status(item["vk_id"], new_status)
                                    print(f"[LOG] Weekly не ушел {item['vk_id']}: {exc}")

                time.sleep(30)

            except Exception as exc:
                print(f"[LOG] Ошибка weekly_sender: {exc}")
                time.sleep(60)

    def get_message_meta(self, message_id: int) -> Dict[str, Any]:
        try:
            response = self.vk.messages.getById(message_ids=message_id)
            items = response.get("items", [])
            return items[0] if items else {}
        except Exception as exc:
            print(f"[LOG] Не удалось получить мета сообщения {message_id}: {exc}")
            return {}

    def run(self) -> None:
        while True:
            try:
                print("Бот запущен и слушает сообщения...")
                for event in self.longpoll.listen():
                    if event.type != VkEventType.MESSAGE_NEW or not event.to_me:
                        continue

                    user_id = getattr(event, "user_id", None)
                    if user_id not in self.allowed_users:
                        continue

                    msg_info = self.get_message_meta(event.message_id)
                    cmid = msg_info.get("conversation_message_id")
                    current_text = self.normalize_text(getattr(event, "text", ""))
                    attachment_types = set(getattr(event, "attachments", {}).values()) if getattr(event, "attachments", None) else set()

                    print(f"[LOG] Новое сообщение от {user_id}: {current_text}")
                    print(f"[LOG] Вложения: {sorted(attachment_types) if attachment_types else 'нет'}")

                    if cmid and current_text and not attachment_types:
                        self.send_reaction(user_id, cmid, current_text)

                    if self.should_skip_auto_reply(user_id, current_text, attachment_types):
                        continue

                    with self.buffer_lock:
                        self.message_buffer.setdefault(user_id, []).append(current_text)
                        if user_id in self.processing_users:
                            continue
                        self.processing_users.add(user_id)
                        threading.Thread(target=self.process_combined_messages, args=(user_id,), daemon=True).start()

            except Exception as exc:
                print(f"[LOG] Ошибка цикла: {exc}")
                time.sleep(5)
