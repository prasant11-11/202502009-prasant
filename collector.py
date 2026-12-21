"""collector.py - Collects data from the Opinet open API (web requests)."""
import requests

from config import API_BASE, MAX_RESULTS, REQUEST_TIMEOUT


class OpinetError(Exception):
    """Raised when the API cannot be reached or returns bad data."""


class OpinetCollector:
    def __init__(self, api_key=""):
        self.api_key = api_key.strip()
        self.session = requests.Session()
        self.session.headers["User-Agent"] = "GasFinder/1.0 (student project)"

    # -- low level -------------------------------------------------------
    def _get(self, endpoint, **params):
        if not self.api_key:
            raise OpinetError("No Opinet API key. Set it in Settings > API Key.")
        params.update(code=self.api_key, out="json")
        try:
            resp = self.session.get(f"{API_BASE}/{endpoint}", params=params,
                                    timeout=REQUEST_TIMEOUT)
            resp.raise_for_status()
        except requests.RequestException as e:
            raise OpinetError(f"Network error: {e}") from e
        try:
            data = resp.json()
        except ValueError as e:
            raise OpinetError("Invalid response from Opinet. "
                              "Check that your API key is correct.") from e
        return data.get("RESULT", {}).get("OIL", []) or []

    # -- public API ------------------------------------------------------
    def get_areas(self, sido=""):
        """sido='' -> list of provinces, sido='01' -> districts of Seoul."""
        return self._get("areaCode.do", area=sido)

    def get_all_areas(self):
        """All provinces plus every district: {'': [provinces], '01': [...], ...}."""
        result = {"": self.get_areas("")}
        for sido in result[""]:
            code = sido.get("AREA_CD")
            if code:
                result[code] = self.get_areas(code)
        return result

    def get_cheapest_stations(self, area_code, prodcd, count=MAX_RESULTS):
        """Cheapest stations in a province (2-digit) or district (4-digit)."""
        return self._get("lowTop10.do", prodcd=prodcd, area=area_code,
                         cnt=min(count, MAX_RESULTS))

    def get_station_detail(self, uni_id):
        rows = self._get("detailById.do", id=uni_id)
        return rows[0] if rows else None

    def get_national_average(self):
        """Today's national average price for every fuel type."""
        return self._get("avgAllPrice.do")
