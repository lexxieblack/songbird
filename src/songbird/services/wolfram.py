import httpx
from structlog import BoundLogger

from songbird.config import Settings
from songbird.models.exception import WolframError
from songbird.utils.logging import get_logger


class WolframService:
    def __init__(
        self,
        settings: Settings,
        logger: BoundLogger | None = None,
    ) -> None:
        self._api_key = settings.wolfram.api_key
        self._api_url = "https://api.wolframalpha.com/v1/simple"
        self._logger = logger or get_logger(__name__)
        self._client = httpx.AsyncClient(timeout=httpx.Timeout(10.0), follow_redirects=True)

    async def close(self) -> None:
        await self._client.aclose()

    async def query(self, question: str) -> bytes:
        # Wolfram only recolors its own text elements, never the result content, so a dark
        # background leaves black text on black. Ship the default light image.
        params = {
            "i": question,
            "appid": self._api_key,
        }

        try:
            self._logger.info(
                "Wolfram query started",
                query=question,
            )

            response = await self._client.get(self._api_url, params=params)

            self._logger.info(
                "Wolfram query completed",
                query=question,
                status_code=response.status_code,
            )

            # Handle different error status codes
            if response.status_code == 501:
                raise WolframError("Wolfram Alpha could not understand the query")
            elif response.status_code == 400:
                raise WolframError("Invalid query format")
            elif response.is_error:
                raise WolframError("Error querying Wolfram Alpha")

            result_gif = response.content

            if not result_gif:
                raise WolframError("No result returned from Wolfram Alpha")

            return result_gif

        except WolframError:
            raise

        except httpx.TimeoutException as e:
            self._logger.exception(
                "Wolfram query timed out",
                query=question,
                error=e,
            )
            raise WolframError("Request to Wolfram Alpha timed out") from e

        except httpx.RequestError as e:
            self._logger.exception(
                "Wolfram query failed",
                query=question,
                error=e,
            )
            raise WolframError("Network error while querying Wolfram Alpha") from e

        except Exception as e:
            self._logger.exception(
                "Wolfram query failed",
                query=question,
                error=e,
            )
            raise
