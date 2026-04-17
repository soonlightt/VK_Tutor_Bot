from supabase import create_client, Client

class SupabaseManager:
    def __init__(self, url: str, key: str):
        # Инициализируем соединение
        self.supabase: Client = create_client(url, key)

    def get_student_by_id(self, vk_id: int):
        """Достаем инфу об ученике (ФИО, баллы, статус плана)"""
        try:
            result = self.supabase.table("students").select("*").eq("vk_id", vk_id).execute()
            return result.data[0] if result.data else None
        except Exception as e:
            print(f"Ошибка при поиске ученика: {e}")
            return None

    def add_message_to_history(self, vk_id: int, role: str, content: str):
        """Записываем сообщение в историю (роль: 'user' или 'assistant')"""
        try:
            self.supabase.table("chat_history").insert({
                "user_id": vk_id,
                "role": role,
                "content": content
            }).execute()
        except Exception as e:
            print(f"Ошибка при сохранении сообщения: {e}")

    def get_chat_context(self, vk_id: int, limit: int = 5):
        """Достаем последние N сообщений для GPT, чтобы была память"""
        try:
            result = self.supabase.table("chat_history") \
                .select("role", "content") \
                .eq("user_id", vk_id) \
                .order("created_at", desc=True) \
                .limit(limit) \
                .execute()
            
            # Переворачиваем, чтобы история была в правильном порядке (старые -> новые)
            history = [{"role": msg["role"], "content": msg["content"]} for msg in reversed(result.data)]
            return history
        except Exception as e:
            print(f"Ошибка при получении истории: {e}")
            return []