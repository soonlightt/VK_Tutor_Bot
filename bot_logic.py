import vk_api
from vk_api.longpoll import VkLongPoll, VkEventType
from openai import OpenAI
import time, random, threading
import datetime
import pytz
from db_manager import SupabaseManager

class TutorBot:
    def __init__(self, vk_token, ai_token, base_url, db_url, db_key):

        self.client = OpenAI(api_key=ai_token, base_url=base_url)
        self.vk_session = vk_api.VkApi(token=vk_token)
        self.vk = self.vk_session.get_api()
        self.longpoll = VkLongPoll(self.vk_session)
        self.db = SupabaseManager(db_url, db_key) # Подрубаем базу данных

        # Переменные бота
        self.ALLOWED_USERS = []
        self.MESSAGE_BUFFER = {}
        self.LAST_GREETING_DATE = {}
        self.KNOWLEDGE_BASE = ""
        self.REGLAMENT = ""

        self.load_data()
        
        # Запускаем рассылку в фоне
        threading.Thread(target=self.weekly_sender, daemon=True).start()

    def load_data(self):
        try:
            with open("students.txt", "r", encoding="utf-8") as f:
                self.ALLOWED_USERS = [int(line.strip()) for line in f if line.strip().isdigit()]
        except Exception: 
            self.ALLOWED_USERS = [1090846693] # Твой ID

        try:
            with open("rules.txt", "r", encoding="utf-8") as f:
                self.KNOWLEDGE_BASE = f.read()
        except: 
            self.KNOWLEDGE_BASE = "Правила не найдены."

        try:
            with open("reglament.txt", "r", encoding="utf-8") as f:
                self.REGLAMENT = f.read()
        except: 
            self.REGLAMENT = "Регламент не найден."

    def send_reaction(self, peer_id, cmid, text):
        text_lower = text.lower()
        stop_words = ["поддерж", "помоги", "не работает", "ошибка", "жалоба", "проблема", "ссылк"]
        if any(word in text_lower for word in stop_words) or len(text) > 30:
            return 

        reaction_id = 1 
        if any(word in text_lower for word in ["спасибо", "супер", "благодарю", "лучший", "спасиб", "жду", "от души", "сяба", "спс", "кайф"]):
            reaction_id = 2 
        elif any(word in text_lower for word in ["ахах", "хаха", "лол", "хд", "хдд", "хддд", "XD", "😂"]):
            reaction_id = 3
        elif any(word in text_lower for word in ["ок", "хорошо", "понял", "договорились", "оке"]):
            reaction_id = 1
        else:
            return 

        try:
            self.vk.messages.sendReaction(peer_id=peer_id, cmid=cmid, reaction_id=reaction_id)
        except:
            pass

    def ask_ai(self, user_id, question):

        try:

            # 1. ДОСТАЕМ ДАННЫЕ ИЗ БАЗЫ
            student = self.db.get_student_by_id(user_id)
            history = self.db.get_chat_context(user_id, limit=5) # Последние 5 сообщений

            # Формируем персональный контекст
            student_context = ""
            if student:
                student_context = f"Ученик: {student['full_name']}. Входной балл: {student['entry_score']}. План: {student['plan_status']}."
            else:
                student_context = "Ученик не найден в таблице."

            # Логика времени и приветствий
            tz_moscow = pytz.timezone('Europe/Moscow')
            now = datetime.datetime.now(tz_moscow)
            current_date = now.strftime("%Y-%m-%d")

            if self.LAST_GREETING_DATE.get(user_id) != current_date:
                greeting_instruction = f"Текущее время: {now.strftime('%H:%M')}. Здоровайся по времени суток."
            else:
                greeting_instruction = "ТЫ УЖЕ ЗДОРОВАЛСЯ СЕГОДНЯ. Никаких 'привет', 'добрый день'. Сразу к делу."

            system_prompt = (
                f"{greeting_instruction}\n"
                f"Ты — организационный куратор. {student_context}\n"
                f"Твои личные инструкции:\n{self.KNOWLEDGE_BASE}\n\n"
                #upd row
                f"ВАЖНО ПРО ССЫЛКИ: ВКонтакте не поддерживает Markdown. НИКОГДА не прячь ссылки в текст (не используй формат [Текст](URL)). Если нужно дать ссылку, просто пиши подводку и вставляй голую ссылку (URL) обычным текстом.\n\n"
                f"Если ученик говорит свой балл, ты ОБЯЗАТЕЛЬНО пишешь в конце ответа [UPDATE_SCORE:число].\n"
                f"Твои ответы должны быть в стиле Владислава.\n\n"
                f"Регламент:\n{self.REGLAMENT}"
            )

            # Собираем сообщения (Система + Память из базы + Новый вопрос)
            messages = [{"role": "system", "content": system_prompt}]
            messages.extend(history)
            messages.append({"role": "user", "content": question})

            # 2. СОХРАНЯЕМ ВОПРОС УЧЕНИКА В БАЗУ
            self.db.add_message_to_history(user_id, "user", question)

            # 3. ЗАПРОС К VSEGPT
            response = self.client.chat.completions.create(
                model="gpt-4o-mini",
                messages=messages
            )

            answer = response.choices[0].message.content          

            # ВОТ ЭТОТ ПРИНТ ПОКАЖЕТ ВСЁ
            print(f"\n[LOG] ИИ выдал текст: {answer}") 

            if "[UPDATE_SCORE:" in answer:
                score_val = answer.split("[UPDATE_SCORE:")[1].split("]")[0]
                print(f"[LOG] Пытаюсь обновить балл на: {score_val}")
                
                # ВОТ ЭТОЙ СТРОЧКИ НЕ ХВАТАЛО:
                self.db.update_student_data(user_id, {"last_score": int(score_val)}) 
                
                # И чистим ответ для ученика
                answer = answer.split("[UPDATE_SCORE:")[0].strip()

            # 4. СОХРАНЯЕМ ОТВЕТ БОТА В БАЗУ
            self.db.add_message_to_history(user_id, "assistant", answer)

            # Проверка на приветствие
            greetings = ["привет", "добр", "здравствуй"]
            if any(g in answer.lower() for g in greetings):
                self.LAST_GREETING_DATE[user_id] = current_date              

            return answer
        except Exception as e:
            print(f"Ошибка ИИ: {e}")
            return "Секунду, сверюсь с расписанием и отвечу!"


    # def process_combined_messages(self, user_id):
    #     wait_time = random.randint(30, 40)
    #     time.sleep(wait_time)
        
    #     if user_id in self.MESSAGE_BUFFER:
    #         try:
    #             history = self.vk.messages.getHistory(peer_id=user_id, count=1)
    #             if history['items'] and history['items'][0]['from_id'] == 1090846693:
    #                 print(f"Влад уже ответил {user_id}. Отмена.")
    #                 del self.MESSAGE_BUFFER[user_id]
    #                 return
    #         except Exception as e:
    #             print(f"Ошибка истории: {e}")

    #         full_text = "\n".join(self.MESSAGE_BUFFER[user_id])
    #         if "[МЕДИАТРИГГЕР]" in full_text or "[Стикер/Медиа]" in full_text:
    #             print(f"Медиа от {user_id}. Оставляем Владу.")
    #             del self.MESSAGE_BUFFER[user_id]
    #             return 

    #         del self.MESSAGE_BUFFER[user_id] 
            
    #         self.vk.messages.setActivity(type='typing', peer_id=user_id)
    #         time.sleep(random.randint(5, 10))
            
    #         reply = self.ask_ai(user_id, full_text).replace("—", "-").replace("–", "-")
            
    #         try:
    #             self.vk.messages.send(user_id=user_id, message=reply, random_id=random.getrandbits(31))
    #         except Exception as e:
    #             print(f"Ошибка отправки: {e}")

    def process_combined_messages(self, user_id):
        wait_time = random.randint(20, 30)
        time.sleep(wait_time)
        
        # Безопасно забираем данные из буфера и удаляем ключ
        messages_list = self.MESSAGE_BUFFER.pop(user_id, [])
        if not messages_list:
            return 

        full_text = "\n".join(messages_list)

        # Проверка, не ответил ли ты уже вручную (флаг исходящего сообщения)
        try:
            history = self.vk.messages.getHistory(peer_id=user_id, count=1)
            if history['items'] and history['items'][0]['out'] == 1:
                print(f"[LOG] Влад уже ответил {user_id} вручную. Отмена.")
                return
        except Exception as e:
            print(f"[LOG] Ошибка истории: {e}")

        if "[МЕДИАТРИГГЕР]" in full_text or "[Стикер/Медиа]" in full_text:
            print(f"[LOG] Медиа от {user_id}. Оставляем Владу.")
            return 
            
        self.vk.messages.setActivity(type='typing', peer_id=user_id)
        time.sleep(random.randint(5, 10))
        
        reply = self.ask_ai(user_id, full_text).replace("—", "-").replace("–", "-")
        
        try:
            self.vk.messages.send(user_id=user_id, message=reply, random_id=random.getrandbits(31))
            print(f"[LOG] Отправлен ответ {user_id}: {reply}")
        except Exception as e:
            print(f"[LOG] Ошибка отправки: {e}")

    def weekly_sender(self):
        target_date = datetime.datetime(2026, 4, 11, 10, 0)
        while True:
            now = datetime.datetime.now()
            if now >= target_date and now.weekday() == 5:
                for user_id in self.ALLOWED_USERS:
                    try:
                        self.vk.messages.send(
                            user_id=user_id, 
                            message="Привет! Как проходит обучение? Нужна ли помощь с планом?", 
                            random_id=random.getrandbits(31)
                        )
                        time.sleep(1) 
                    except: pass
                target_date += datetime.timedelta(days=7)
            time.sleep(3600)

    # def run(self):
    #     while True:
    #         try:
    #             print("Бот запущен и слушает сообщения...")
    #             for event in self.longpoll.listen():
    #                 if event.type == VkEventType.MESSAGE_NEW and event.to_me:
    #                     if event.user_id in self.ALLOWED_USERS:
    #                         cmid = None
    #                         try:
    #                             msg_info = self.vk.messages.getById(message_ids=event.message_id)['items'][0]
    #                             cmid = msg_info.get('conversation_message_id')
    #                         except: pass
                            
    #                         if cmid and event.text:
    #                             self.send_reaction(event.user_id, cmid, event.text)

    #                         has_manual_stuff = any(v in ['photo', 'audiomsg', 'doc', 'video'] for v in event.attachments.values())
    #                         current_text = event.text if event.text else ""
    #                         if has_manual_stuff:
    #                             current_text = f"{current_text} [МЕДИАТРИГГЕР]".strip()

    #                         if event.user_id not in self.MESSAGE_BUFFER:
    #                             self.MESSAGE_BUFFER[event.user_id] = [current_text]
    #                             threading.Thread(target=self.process_combined_messages, args=(event.user_id,)).start()
    #                         else:
    #                             self.MESSAGE_BUFFER[event.user_id].append(current_text)
    #         except Exception as e:
    #             print(f"Ошибка цикла: {e}")
    #             time.sleep(5)

    def run(self):
        while True:
            try:
                print("Бот запущен и слушает сообщения...")
                for event in self.longpoll.listen():
                    if event.type == VkEventType.MESSAGE_NEW and event.to_me:
                        if event.user_id in self.ALLOWED_USERS:
                            cmid = None
                            try:
                                msg_info = self.vk.messages.getById(message_ids=event.message_id)['items'][0]
                                cmid = msg_info.get('conversation_message_id')
                            except: pass
                            
                            if cmid and event.text:
                                self.send_reaction(event.user_id, cmid, event.text)

                            has_manual_stuff = any(v in ['photo', 'audiomsg', 'doc', 'video'] for v in event.attachments.values())
                            current_text = event.text if event.text else ""
                            
                            # === ДОБАВЛЕНО ЛОГИРОВАНИЕ ===
                            print(f"[LOG] Новое сообщение от {event.user_id}: {current_text}")

                            if has_manual_stuff:
                                current_text = f"{current_text} [МЕДИАТРИГГЕР]".strip()

                            if event.user_id not in self.MESSAGE_BUFFER:
                                self.MESSAGE_BUFFER[event.user_id] = [current_text]
                                threading.Thread(target=self.process_combined_messages, args=(event.user_id,)).start()
                            else:
                                self.MESSAGE_BUFFER[event.user_id].append(current_text)
            except Exception as e:
                print(f"[LOG] Ошибка цикла: {e}")
                time.sleep(5)