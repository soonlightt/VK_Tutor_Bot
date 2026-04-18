from supabase import create_client, Client


class SupabaseManager:
    def __init__(self, url: str, key: str):
        self.supabase: Client = create_client(url, key)

    def get_student_by_id(self, vk_id: int):
        try:
            result = self.supabase.table("students").select("*").eq("vk_id", vk_id).execute()
            return result.data[0] if result.data else None
        except Exception as e:
            print(f"[DB] Ошибка при поиске ученика: {e}")
            return None

    def add_message_to_history(self, vk_id: int, role: str, content: str):
        try:
            self.supabase.table("chat_history").insert({
                "user_id": vk_id,
                "role": role,
                "content": content
            }).execute()
        except Exception as e:
            print(f"[DB] Ошибка при сохранении сообщения: {e}")

    def get_chat_context(self, vk_id: int, limit: int = 10):
        try:
            result = (
                self.supabase.table("chat_history")
                .select("role, content")
                .eq("user_id", vk_id)
                .order("created_at", desc=True)
                .limit(limit)
                .execute()
            )
            return [{"role": msg["role"], "content": msg["content"]} for msg in reversed(result.data)]
        except Exception as e:
            print(f"[DB] Ошибка при получении истории: {e}")
            return []

    def update_student_data(self, vk_id: int, data: dict):
        try:
            self.supabase.table("students").update(data).eq("vk_id", vk_id).execute()
        except Exception as e:
            print(f"[DB] Ошибка при обновлении ученика: {e}")

    def update_contact_status(self, vk_id: int, status: str):
        try:
            self.supabase.table("students").update({"contact_status": status}).eq("vk_id", vk_id).execute()
        except Exception as e:
            print(f"[DB] Ошибка при обновлении contact_status: {e}")

    def get_students_for_weekly(self):
        try:
            result = (
                self.supabase.table("students")
                .select("vk_id, full_name, contact_status, plan_status")
                .execute()
            )
            return result.data or []
        except Exception as e:
            print(f"[DB] Ошибка при получении учеников для weekly: {e}")
            return []

    def update_last_mock_info(self, vk_id: int, month_name: str):
        candidate_payloads = [
            {"last_mock_name": month_name},
            {"last_mock_month": month_name},
            {"last_probnik": month_name},
            {"last_mock": month_name},
            {"memory_summary": f"Последний пробник: {month_name}"},
        ]

        for payload in candidate_payloads:
            try:
                self.supabase.table("students").update(payload).eq("vk_id", vk_id).execute()
                return
            except Exception:
                continue
