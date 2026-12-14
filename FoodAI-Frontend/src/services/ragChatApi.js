const API_BASE_URL = import.meta.env.VITE_FOODAI_API_BASE_URL?.trim();

function isRecord(value) {
  return value !== null && typeof value === "object" && !Array.isArray(value);
}

function isNullableString(value) {
  return value === null || typeof value === "string";
}

function isNullableNumber(value) {
  return value === null || (typeof value === "number" && Number.isFinite(value));
}

function validateConversationState(value) {
  if (value === null) {
    return null;
  }

  if (
    !isRecord(value) ||
    !(value.food_item === null || typeof value.food_item === "string") ||
    !Number.isInteger(value.requested_count) ||
    value.requested_count < 1 ||
    value.requested_count > 50 ||
    typeof value.awaiting_food_item !== "boolean"
  ) {
    throw new Error("Trạng thái hội thoại nhận được không đúng định dạng.");
  }

  return value;
}

function getErrorMessage(payload, status) {
  const questionError = payload?.errors?.question;
  const candidates = [
    Array.isArray(questionError) ? questionError[0] : null,
    payload?.title,
    payload?.detail,
    payload?.message,
  ];
  const message = candidates.find(
    (candidate) => typeof candidate === "string" && candidate.trim(),
  );

  if (message) {
    return message;
  }

  if (status === 400) {
    return "Câu hỏi chưa hợp lệ. Vui lòng kiểm tra nội dung và thử lại.";
  }

  if (status === 502 || status === 503 || status === 504) {
    return "Dịch vụ tư vấn hiện chưa thể xử lý yêu cầu. Vui lòng thử lại sau.";
  }

  return `Không thể gửi câu hỏi (mã lỗi ${status}). Vui lòng thử lại.`;
}

function validatePlace(place) {
  if (
    !isRecord(place) ||
    !Number.isInteger(place.Id) ||
    typeof place.PlaceId !== "string" ||
    typeof place.Name !== "string" ||
    typeof place.Address !== "string" ||
    !isNullableString(place.Category) ||
    !isNullableNumber(place.Latitude) ||
    !isNullableNumber(place.Longitude) ||
    !isNullableString(place.OpeningHours) ||
    typeof place.distance !== "number" ||
    !Number.isFinite(place.distance)
  ) {
    throw new Error("Dữ liệu địa điểm nhận được không đúng định dạng.");
  }

  return place;
}

function validateResponse(payload) {
  if (
    !isRecord(payload) ||
    typeof payload.question !== "string" ||
    typeof payload.answer !== "string" ||
    !Array.isArray(payload.retrieved_places) ||
    typeof payload.search_time_ms !== "number" ||
    !Number.isFinite(payload.search_time_ms) ||
    typeof payload.generation_time_ms !== "number" ||
    !Number.isFinite(payload.generation_time_ms) ||
    typeof payload.total_time_ms !== "number" ||
    !Number.isFinite(payload.total_time_ms) ||
    !("conversation_state" in payload)
  ) {
    throw new Error("FoodAI.Api trả về dữ liệu không đúng định dạng.");
  }

  return {
    question: payload.question,
    answer: payload.answer,
    retrieved_places: payload.retrieved_places.map(validatePlace),
    search_time_ms: payload.search_time_ms,
    generation_time_ms: payload.generation_time_ms,
    total_time_ms: payload.total_time_ms,
    conversation_state: validateConversationState(payload.conversation_state),
  };
}

export async function sendRagChatMessage(question, conversationState = null) {
  const normalizedQuestion = question.trim();

  if (!normalizedQuestion) {
    throw new Error("Vui lòng nhập câu hỏi trước khi gửi.");
  }

  if (!API_BASE_URL) {
    throw new Error(
      "Chưa cấu hình VITE_FOODAI_API_BASE_URL. Hãy tạo file .env.local theo hướng dẫn trong .env.example.",
    );
  }

  let response;

  try {
    response = await fetch(
      `${API_BASE_URL.replace(/\/+$/, "")}/api/chat/rag`,
      {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          question: normalizedQuestion,
          conversation_state: conversationState,
        }),
      },
    );
  } catch (error) {
    if (error instanceof TypeError) {
      throw new Error(
        "Không thể kết nối FoodAI.Api. Hãy kiểm tra API đang chạy và cấu hình CORS.",
        { cause: error },
      );
    }

    throw error;
  }

  if (!response.ok) {
    const errorPayload = await response.json().catch(() => null);
    throw new Error(getErrorMessage(errorPayload, response.status));
  }

  let payload;

  try {
    payload = await response.json();
  } catch (error) {
    throw new Error("FoodAI.Api trả về phản hồi không đọc được.", {
      cause: error,
    });
  }

  return validateResponse(payload);
}
