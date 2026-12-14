import { useEffect, useRef, useState } from "react";
import "./App.css";
import PlacesMap from "./PlacesMap";
import { sendRagChatMessage } from "./services/ragChatApi";

const PLACES_API_URL = "http://localhost:5157/api/places/geoapify-search";

function getPlaceMapUrls(place) {
  const { Latitude: latitude, Longitude: longitude } = place;
  if (
    !Number.isFinite(latitude) ||
    latitude < -90 ||
    latitude > 90 ||
    !Number.isFinite(longitude) ||
    longitude < -180 ||
    longitude > 180
  ) {
    return null;
  }

  const coordinates = encodeURIComponent(`${latitude},${longitude}`);
  return {
    map: `https://www.google.com/maps/search/?api=1&query=${coordinates}`,
    directions: `https://www.google.com/maps/dir/?api=1&destination=${coordinates}`,
  };
}

function App() {
  const [activeMode, setActiveMode] = useState("chat");
  const [keyword, setKeyword] = useState("");
  const [places, setPlaces] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [currentLocation, setCurrentLocation] = useState(null);
  const [radiusKm, setRadiusKm] = useState(3);
  const [locationError, setLocationError] = useState("");
  const [chatInput, setChatInput] = useState("");
  const [chatMessages, setChatMessages] = useState([]);
  const [chatConversationState, setChatConversationState] = useState(null);
  const [chatLoading, setChatLoading] = useState(false);
  const chatWindowRef = useRef(null);
  const chatRequestInFlight = useRef(false);
  const chatMessageId = useRef(0);

  useEffect(() => {
    if (activeMode === "chat" && chatWindowRef.current) {
      chatWindowRef.current.scrollTop = chatWindowRef.current.scrollHeight;
    }
  }, [activeMode, chatMessages]);

  async function searchPlaces(search = "") {
    setLoading(true);
    setError("");

    try {
      const url = search.trim()
        ? `${PLACES_API_URL}?keyword=${encodeURIComponent(search.trim())}`
        : PLACES_API_URL;
      const response = await fetch(url);

      if (!response.ok) {
        const errorData = await response.json().catch(() => null);
        throw new Error(errorData?.detail || `Lỗi API: ${response.status}`);
      }

      setPlaces(await response.json());
    } catch (searchError) {
      setError(
        searchError instanceof TypeError
          ? "Không kết nối được dịch vụ tìm địa chỉ. Hãy kiểm tra API FoodAI đang chạy."
          : searchError.message || "Không kết nối được dịch vụ tìm địa chỉ.",
      );
    } finally {
      setLoading(false);
    }
  }

  async function handleChatSubmit(event) {
    event.preventDefault();
    const question = chatInput.trim();

    if (!question || chatRequestInFlight.current) {
      return;
    }

    chatRequestInFlight.current = true;
    setChatLoading(true);
    setChatInput("");

    const messageId = ++chatMessageId.current;
    setChatMessages((messages) => [
      ...messages,
      { id: messageId, question, status: "pending" },
    ]);

    try {
      const response = await sendRagChatMessage(
        question,
        chatConversationState,
      );
      setChatConversationState(response.conversation_state);
      setChatMessages((messages) =>
        messages.map((message) =>
          message.id === messageId
            ? {
                ...message,
                status: "complete",
                answer: response.answer,
                places: response.retrieved_places,
              }
            : message,
        ),
      );
    } catch (requestError) {
      setChatMessages((messages) =>
        messages.map((message) =>
          message.id === messageId
            ? {
                ...message,
                status: "error",
                error:
                  requestError instanceof Error
                    ? requestError.message
                    : "Không gửi được câu hỏi. Vui lòng thử lại.",
              }
            : message,
        ),
      );
    } finally {
      chatRequestInFlight.current = false;
      setChatLoading(false);
    }
  }

  function handleChatKeyDown(event) {
    if (event.key === "Enter" && !event.shiftKey) {
      event.preventDefault();
      event.currentTarget.form?.requestSubmit();
    }
  }

  function chooseMode(mode) {
    setActiveMode(mode);
    setError("");

    if (mode === "address") {
      searchPlaces(keyword);
    }
  }

  function handleSearch(event) {
    event.preventDefault();
    searchPlaces(keyword);
  }

  function getCurrentLocation() {
    setLocationError("");

    if (!navigator.geolocation) {
      setLocationError("Trình duyệt không hỗ trợ định vị.");
      return;
    }

    navigator.geolocation.getCurrentPosition(
      (position) => {
        setCurrentLocation({
          lat: position.coords.latitude,
          lon: position.coords.longitude,
        });
      },
      (locationRequestError) => {
        if (locationRequestError.code === 1) {
          setLocationError("Bạn chưa cấp quyền truy cập vị trí.");
        } else if (locationRequestError.code === 2) {
          setLocationError("Không xác định được vị trí hiện tại.");
        } else {
          setLocationError("Hết thời gian chờ lấy vị trí.");
        }
      },
      { enableHighAccuracy: true, timeout: 15000, maximumAge: 0 },
    );
  }

  function calculateDistance(lat1, lon1, lat2, lon2) {
    const earthRadiusKm = 6371;
    const toRadians = (value) => (value * Math.PI) / 180;
    const latitudeDelta = toRadians(lat2 - lat1);
    const longitudeDelta = toRadians(lon2 - lon1);
    const value =
      Math.sin(latitudeDelta / 2) ** 2 +
      Math.cos(toRadians(lat1)) *
        Math.cos(toRadians(lat2)) *
        Math.sin(longitudeDelta / 2) ** 2;

    return earthRadiusKm * 2 * Math.atan2(Math.sqrt(value), Math.sqrt(1 - value));
  }

  const nearbyPlaces = currentLocation
    ? places
        .map((place) => ({
          ...place,
          distance: calculateDistance(
            currentLocation.lat,
            currentLocation.lon,
            Number(place.lat),
            Number(place.lon),
          ),
        }))
        .filter((place) => place.distance <= radiusKm)
        .sort((first, second) => first.distance - second.distance)
    : places;

  return (
    <main className="app-shell">
      <header className="topbar">
        <a className="brand" href="#" aria-label="FoodAI trang chủ">
          <span className="brand-mark" aria-hidden="true">F</span>
          <span>Food<span className="brand-accent">AI</span></span>
        </a>
        <span className="topbar-caption">Trợ lý ẩm thực của bạn</span>
      </header>

      <section className="welcome">
        <div className="welcome-copy">
          <span className="eyebrow"><span className="status-dot" /> LUÔN SẴN SÀNG CÙNG BẠN</span>
          <h1>Ăn ngon hơn,<br /><span>bắt đầu từ đây.</span></h1>
          <p>Hỏi FoodAI để tìm cảm hứng cho bữa ăn, hoặc khám phá những địa điểm ngon quanh bạn.</p>
        </div>
        <div className="welcome-art" aria-hidden="true">
          <span className="art-sparkle sparkle-one">✦</span>
          <span className="art-sparkle sparkle-two">✦</span>
          <span className="art-plate"><span>🥗</span></span>
          <span className="art-orbit orbit-one" />
          <span className="art-orbit orbit-two" />
        </div>
      </section>

      <section className="mode-section" aria-label="Chọn tính năng">
        <button
          type="button"
          className={`mode-card ${activeMode === "chat" ? "mode-card-active" : ""}`}
          onClick={() => chooseMode("chat")}
          aria-pressed={activeMode === "chat"}
        >
          <span className="mode-icon chat-icon" aria-hidden="true">✦</span>
          <span className="mode-card-copy">
            <strong>ChatFood</strong>
            <span>Hỏi đáp cùng trợ lý ẩm thực</span>
          </span>
          <span className="mode-arrow" aria-hidden="true">↗</span>
        </button>
        <button
          type="button"
          className={`mode-card ${activeMode === "address" ? "mode-card-active" : ""}`}
          onClick={() => chooseMode("address")}
          aria-pressed={activeMode === "address"}
        >
          <span className="mode-icon address-icon" aria-hidden="true">⌖</span>
          <span className="mode-card-copy">
            <strong>Địa chỉ</strong>
            <span>Tìm địa điểm ăn uống quanh bạn</span>
          </span>
          <span className="mode-arrow" aria-hidden="true">↗</span>
        </button>
      </section>

      {activeMode === "chat" ? (
        <section className="content-panel chat-panel" aria-labelledby="chat-title">
          <div className="panel-heading">
            <div>
              <span className="panel-kicker">CHATFOOD</span>
              <h2 id="chat-title">Hỏi về địa điểm ăn uống</h2>
            </div>
            <span className="preview-badge">TRỢ LÝ RAG</span>
          </div>

          <div
            className="chat-window"
            ref={chatWindowRef}
            role="log"
            aria-live="polite"
            aria-busy={chatLoading}
          >
            {chatMessages.length === 0 ? (
              <div className="chat-empty-state">
                <div className="assistant-avatar" aria-hidden="true">F</div>
                <p>
                  Hãy đặt câu hỏi về địa điểm ăn uống tại Hà Nội. FoodAI sẽ trả lời
                  dựa trên dữ liệu hiện có.
                </p>
              </div>
            ) : (
              chatMessages.map((message) => (
                <article className="conversation-turn" key={message.id}>
                  <div className="user-message-row">
                    <p className="user-message-bubble">{message.question}</p>
                  </div>

                  <div className="assistant-message-row">
                    <div className="assistant-avatar" aria-hidden="true">F</div>
                    <div className="chat-message">
                      <span className="message-author">FoodAI</span>
                      {message.status === "pending" ? (
                        <p className="chat-pending">Đang tìm thông tin phù hợp...</p>
                      ) : message.status === "error" ? (
                        <p className="chat-error" role="alert">{message.error}</p>
                      ) : (
                        <>
                          <p className="chat-answer">{message.answer}</p>
                          {message.places.length > 0 && (
                            <div className="chat-place-list" aria-label="Địa điểm được tìm thấy">
                              {message.places.map((place) => {
                                const mapUrls = getPlaceMapUrls(place);
                                return (
                                  <article className="chat-place-card" key={place.Id}>
                                    <h3>{place.Name}</h3>
                                    <p>{place.Address}</p>
                                    {place.Category && (
                                      <p className="chat-place-category">
                                        Danh mục: {place.Category}
                                      </p>
                                    )}
                                    {place.OpeningHours && (
                                      <p className="chat-place-hours">
                                        Giờ mở cửa: {place.OpeningHours}
                                      </p>
                                    )}
                                    {mapUrls && (
                                      <div className="chat-place-actions">
                                        <a
                                          href={mapUrls.map}
                                          target="_blank"
                                          rel="noopener noreferrer"
                                        >
                                          Xem bản đồ
                                        </a>
                                        <a
                                          href={mapUrls.directions}
                                          target="_blank"
                                          rel="noopener noreferrer"
                                        >
                                          Chỉ đường
                                        </a>
                                      </div>
                                    )}
                                  </article>
                                );
                              })}
                            </div>
                          )}
                        </>
                      )}
                    </div>
                  </div>
                </article>
              ))
            )}
          </div>

          <form className="chat-composer" onSubmit={handleChatSubmit}>
            <textarea
              value={chatInput}
              onChange={(event) => setChatInput(event.target.value)}
              onKeyDown={handleChatKeyDown}
              aria-label="Nhập câu hỏi cho ChatFood"
              placeholder="Ví dụ: Tìm quán cà phê ở Ba Đình"
              rows={2}
            />
            <button
              type="submit"
              disabled={chatLoading || !chatInput.trim()}
              aria-label={chatLoading ? "Đang gửi câu hỏi" : "Gửi câu hỏi"}
            >
              {chatLoading ? "…" : "↑"}
            </button>
          </form>
          <p className="integration-note">Enter để gửi · Shift + Enter để xuống dòng</p>
        </section>
      ) : (
        <section className="content-panel address-panel" aria-labelledby="address-title">
          <div className="panel-heading">
            <div>
              <span className="panel-kicker">KHÁM PHÁ ĐỊA ĐIỂM</span>
              <h2 id="address-title">Tìm món ngon quanh bạn</h2>
              <p className="panel-description">Tìm quán ăn, cà phê và địa điểm yêu thích tại Hà Nội.</p>
            </div>
          </div>

          <form onSubmit={handleSearch} className="address-search">
            <span className="search-icon" aria-hidden="true">⌕</span>
            <input
              value={keyword}
              onChange={(event) => setKeyword(event.target.value)}
              placeholder="Bạn muốn tìm món gì hoặc ở đâu?"
              aria-label="Tìm địa điểm"
            />
            <button type="submit" disabled={loading}>
              {loading ? "Đang tìm..." : "Tìm địa điểm"}
            </button>
          </form>

          <div className="address-tools">
            <button type="button" className="location-button" onClick={getCurrentLocation}>
              <span aria-hidden="true">⌖</span> Vị trí của tôi
            </button>
            <label className="radius-control">
              Bán kính
              <select value={radiusKm} onChange={(event) => setRadiusKm(Number(event.target.value))}>
                <option value={1}>1 km</option>
                <option value={3}>3 km</option>
                <option value={5}>5 km</option>
                <option value={10}>10 km</option>
              </select>
            </label>
            {currentLocation && <span className="location-status">Đang lọc trong {radiusKm} km</span>}
          </div>

          {error && <p className="inline-error" role="alert">{error}</p>}
          {locationError && <p className="inline-error" role="alert">{locationError}</p>}
          {!loading && !error && (
            <p className="results-caption">
              {nearbyPlaces.length > 0
                ? `Tìm thấy ${nearbyPlaces.length} địa điểm`
                : "Chưa có địa điểm phù hợp. Hãy thử tìm kiếm một từ khóa khác."}
            </p>
          )}

          <PlacesMap
            places={nearbyPlaces}
            currentLocation={currentLocation}
            radiusKm={radiusKm}
          />

          {nearbyPlaces.length > 0 && (
            <div className="place-list">
              {nearbyPlaces.map((place, index) => (
                <article
                  className="place-card"
                  key={place.id || `${place.lat}-${place.lon}-${index}`}
                >
                  <span className="place-pin" aria-hidden="true">⌖</span>
                  <div className="place-details">
                    <h3>{place.name || "Địa điểm ăn uống"}</h3>
                    <p>{place.address || "Chưa có địa chỉ"}</p>
                    {currentLocation && <span className="place-distance">{place.distance.toFixed(2)} km từ bạn</span>}
                  </div>
                  <a
                    className="map-link"
                    href={`https://www.openstreetmap.org/?mlat=${place.lat}&mlon=${place.lon}#map=18/${place.lat}/${place.lon}`}
                    target="_blank"
                    rel="noreferrer"
                  >
                    Chỉ đường <span aria-hidden="true">↗</span>
                  </a>
                </article>
              ))}
            </div>
          )}
        </section>
      )}

      <footer className="footer">
        <span>FoodAI</span>
        <span>Ăn ngon, sống vui.</span>
      </footer>
    </main>
  );
}

export default App;
