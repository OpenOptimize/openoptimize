"""The web server's settings. The access log goes through the same redaction as the app's own log."""

from gunicorn.glogging import Logger

from config.redact import RedactTokens, redact


class RedactingLogger(Logger):
    def setup(self, cfg):
        super().setup(cfg)
        # A request it could not answer is named there, address and all.
        self.error_log.addFilter(RedactTokens())

    def atoms(self, resp, req, environ, request_time):
        atoms = super().atoms(resp, req, environ, request_time)
        # The request line, the path, and the page the request came from.
        for key in ("r", "U", "f"):
            if isinstance(atoms.get(key), str):
                atoms[key] = redact(atoms[key])
        return atoms


logger_class = RedactingLogger
accesslog = "-"

# Threads, not the default sync worker. A sync worker that spends longer than the
# timeout on one request is killed, and a large workspace export takes minutes to
# download on a slow line. A threaded worker reports in while a request is sent.
worker_class = "gthread"
threads = 4
