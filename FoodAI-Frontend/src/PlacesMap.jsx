
import { useEffect, useState } from "react";

import {
  MapContainer,
  TileLayer,
  Marker,
  Popup,
  Circle,
  Polyline,
  useMap
} from "react-leaflet";

import L from "leaflet";
import "leaflet/dist/leaflet.css";

const defaultPosition = [21.0285, 105.8542];

const userIcon = new L.DivIcon({
  className: "",
  html: `
    <div style="
      width: 18px;
      height: 18px;
      background: #2563eb;
      border: 3px solid white;
      border-radius: 50%;
      box-shadow: 0 0 8px rgba(0,0,0,0.5);
    "></div>
  `,
  iconSize: [24, 24],
  iconAnchor: [12, 12]
});

function MapUpdater({ currentLocation }) {
  const map = useMap();

  useEffect(() => {
    if (currentLocation) {
      map.flyTo(
        [currentLocation.lat, currentLocation.lon],
        14,
        { duration: 1 }
      );
    }
  }, [currentLocation, map]);

  return null;
}

function RouteLayer({ currentLocation, selectedPlace }) {
  const [route, setRoute] = useState([]);
  const [routeInfo, setRouteInfo] = useState(null);
  const [routeError, setRouteError] = useState("");
  const [routeLoading, setRouteLoading] = useState(false);

  useEffect(() => {
    if (!currentLocation || !selectedPlace) {
      setRoute([]);
      setRouteInfo(null);
      setRouteError("");
      return;
    }

    async function loadRoute() {
      setRouteLoading(true);
      setRouteError("");
      setRoute([]);
      setRouteInfo(null);

      try {
        const start = `${currentLocation.lon},${currentLocation.lat}`;
        const end = `${selectedPlace.lon},${selectedPlace.lat}`;

        const url =
          `https://router.project-osrm.org/route/v1/driving/` +
          `${start};${end}?overview=full&geometries=geojson`;

        const response = await fetch(url);

        if (!response.ok) {
          throw new Error("Không lấy được tuyến đường.");
        }

        const data = await response.json();

        if (data.code !== "Ok" || !data.routes?.length) {
          throw new Error("Không tìm thấy tuyến đường phù hợp.");
        }

        const result = data.routes[0];

        const coordinates = result.geometry.coordinates.map(
          ([lon, lat]) => [lat, lon]
        );

        setRoute(coordinates);

        setRouteInfo({
          distance: (result.distance / 1000).toFixed(2),
          duration: Math.ceil(result.duration / 60)
        });
      } catch (error) {
        setRouteError(error.message);
      } finally {
        setRouteLoading(false);
      }
    }

    loadRoute();
  }, [currentLocation, selectedPlace]);

  return (
    <>
      {route.length > 0 && (
        <Polyline
          positions={route}
          pathOptions={{
            color: "#2563eb",
            weight: 6,
            opacity: 0.8
          }}
        />
      )}

      {selectedPlace && (
        <div style={{
          position: "absolute",
          bottom: "20px",
          left: "50%",
          transform: "translateX(-50%)",
          zIndex: 1000,
          background: "white",
          padding: "12px 18px",
          borderRadius: "10px",
          boxShadow: "0 2px 10px rgba(0,0,0,0.2)",
          minWidth: "220px"
        }}>
          <strong>{selectedPlace.name || "Quán ăn"}</strong>

          {routeLoading && <p>Đang tìm đường...</p>}

          {routeInfo && (
            <p>
              📏 {routeInfo.distance} km
              <br />
              ⏱️ Khoảng {routeInfo.duration} phút lái xe
            </p>
          )}

          {routeError && (
            <p style={{ color: "red" }}>{routeError}</p>
          )}
        </div>
      )}
    </>
  );
}

function PlacesMap({
  places = [],
  currentLocation = null,
  radiusKm = 3
}) {
  const [selectedPlace, setSelectedPlace] = useState(null);

  const center = currentLocation
    ? [currentLocation.lat, currentLocation.lon]
    : defaultPosition;

  return (
    <div style={{
      width: "100%",
      height: "450px",
      marginTop: "20px",
      borderRadius: "12px",
      overflow: "hidden",
      position: "relative"
    }}>
      <MapContainer
        center={center}
        zoom={12}
        style={{
          width: "100%",
          height: "100%"
        }}
      >
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />

        <MapUpdater currentLocation={currentLocation} />

        {currentLocation && (
          <>
            <Marker
              position={[
                currentLocation.lat,
                currentLocation.lon
              ]}
              icon={userIcon}
            >
              <Popup>📍 Vị trí hiện tại của bạn</Popup>
            </Marker>

            <Circle
              center={[
                currentLocation.lat,
                currentLocation.lon
              ]}
              radius={radiusKm * 1000}
              pathOptions={{
                color: "#2563eb",
                fillColor: "#3b82f6",
                fillOpacity: 0.15
              }}
            />
          </>
        )}

        {places.map((place, index) => {
          const lat = Number(place.lat);
          const lon = Number(place.lon);

          if (!Number.isFinite(lat) || !Number.isFinite(lon)) {
            return null;
          }

          return (
            <Marker
              key={place.id || `${lat}-${lon}-${index}`}
              position={[lat, lon]}
              eventHandlers={{
                click: () => {
                  setSelectedPlace({
                    ...place,
                    lat,
                    lon
                  });
                }
              }}
            >
              <Popup>
                <strong>{place.name || "Quán ăn"}</strong>
                <br />
                {place.address || "Chưa có địa chỉ"}
                <br />
                <button
                  onClick={() => {
                    setSelectedPlace({
                      ...place,
                      lat,
                      lon
                    });
                  }}
                >
                  Chỉ đường đến đây
                </button>
              </Popup>
            </Marker>
          );
        })}

        <RouteLayer
          currentLocation={currentLocation}
          selectedPlace={selectedPlace}
        />
      </MapContainer>
    </div>
  );
}

export default PlacesMap;
