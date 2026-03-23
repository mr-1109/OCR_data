"use client";

import {
  Alert,
  Card,
  CardContent,
  CircularProgress,
  LinearProgress,
  Stack,
  Typography,
} from "@mui/material";

function formatEta(seconds) {
  if (seconds == null || seconds <= 0) return null;
  const m = Math.floor(seconds / 60);
  const s = seconds % 60;
  if (m > 0) {
    return `~${m}m ${s}s remaining`;
  }
  return `~${s}s remaining`;
}

export default function StatusCard({ loading, statusText, error, jobStatus }) {
  if (!loading && !statusText && !error && !jobStatus) {
    return null;
  }

  const totalPages = jobStatus?.total_pages || 0;
  const processedPages = jobStatus?.processed_pages || 0;
  const progressPercent = jobStatus?.progress_percent || 0;
  const matchedPages = jobStatus?.matched_pages || 0;
  const skippedPages = jobStatus?.skipped_pages || 0;
  const extractedRowsCount = jobStatus?.extracted_rows_count || 0;
  const etaSeconds = jobStatus?.eta_seconds;
  const etaText = formatEta(etaSeconds);

  return (
    <Card
      sx={{
        borderRadius: 4,
        border: "1px solid rgba(17, 36, 61, 0.08)",
        boxShadow: "0 18px 40px rgba(17, 36, 61, 0.08)",
      }}
    >
      <CardContent sx={{ p: 3 }}>
        <Stack spacing={2} direction="column">
          {loading ? (
            <Stack direction="row" spacing={2} alignItems="center">
              <CircularProgress size={24} />
              <Typography sx={{ color: "#11243d", fontWeight: 600 }}>{statusText}</Typography>
            </Stack>
          ) : null}
          {!loading && statusText ? (
            <Typography sx={{ color: "#335", fontWeight: 600 }}>{statusText}</Typography>
          ) : null}
          {jobStatus ? (
            <Stack spacing={1.2}>
              <Stack direction="row" justifyContent="space-between" alignItems="center">
                <Typography sx={{ color: "#11243d", fontWeight: 700 }}>
                  PDF Processing Progress
                </Typography>
                <Stack direction="row" spacing={2} alignItems="center">
                  {etaText ? (
                    <Typography sx={{ color: "#b65434", fontWeight: 600, fontSize: "0.9rem" }}>
                      {etaText}
                    </Typography>
                  ) : null}
                  <Typography sx={{ color: "#5f6d7d", fontWeight: 700 }}>
                    {progressPercent}%
                  </Typography>
                </Stack>
              </Stack>
              <LinearProgress
                variant={totalPages > 0 || progressPercent > 0 ? "determinate" : "indeterminate"}
                value={progressPercent}
                sx={{
                  height: 12,
                  borderRadius: 999,
                  backgroundColor: "rgba(17, 36, 61, 0.08)",
                  "& .MuiLinearProgress-bar": {
                    borderRadius: 999,
                    background: "linear-gradient(90deg, #b65434 0%, #11243d 100%)",
                  },
                }}
              />
              <Stack direction={{ xs: "column", md: "row" }} spacing={1.5} flexWrap="wrap">
                <Typography sx={{ color: "#5f6d7d" }}>
                  Pages processed: {processedPages}/{totalPages || "?"}
                </Typography>
                <Typography sx={{ color: "#5f6d7d" }}>
                  Matched pages: {matchedPages}
                </Typography>
                <Typography sx={{ color: "#5f6d7d" }}>
                  Skipped pages: {skippedPages}
                </Typography>
                <Typography sx={{ color: "#5f6d7d", fontWeight: 600, color: "#11243d" }}>
                  Extracted rows: {extractedRowsCount}
                </Typography>
              </Stack>
            </Stack>
          ) : null}
          {error ? <Alert severity="error">{error}</Alert> : null}
        </Stack>
      </CardContent>
    </Card>
  );
}
