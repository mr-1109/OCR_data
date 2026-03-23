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

export default function FolderStatusCard({ loading, statusText, error, jobStatus }) {
  if (!loading && !statusText && !error && !jobStatus) {
    return null;
  }

  const totalFiles = jobStatus?.total_files || 0;
  const processedFiles = jobStatus?.processed_files || 0;
  const successfulFiles = jobStatus?.successful_files || 0;
  const failedFiles = jobStatus?.failed_files || 0;
  const currentFile = jobStatus?.current_file || "";
  const progressPercent = jobStatus?.progress_percent || 0;
  const totalPages = jobStatus?.total_pages || 0;
  const processedPages = jobStatus?.processed_pages || 0;
  const etaText = formatEta(jobStatus?.eta_seconds);

  return (
    <Card
      sx={{
        borderRadius: 4,
        border: "1px solid rgba(17, 36, 61, 0.08)",
        boxShadow: "0 18px 40px rgba(17, 36, 61, 0.08)",
      }}
    >
      <CardContent sx={{ p: 3 }}>
        <Stack spacing={2}>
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
                  Folder Processing Progress
                </Typography>
                <Stack direction="row" spacing={2} alignItems="center">
                  {etaText ? (
                    <Typography sx={{ color: "#1f6f52", fontWeight: 600, fontSize: "0.9rem" }}>
                      {etaText}
                    </Typography>
                  ) : null}
                  <Typography sx={{ color: "#5f6d7d", fontWeight: 700 }}>
                    {progressPercent}%
                  </Typography>
                </Stack>
              </Stack>
              <LinearProgress
                variant={totalFiles > 0 || progressPercent > 0 ? "determinate" : "indeterminate"}
                value={progressPercent}
                sx={{
                  height: 12,
                  borderRadius: 999,
                  backgroundColor: "rgba(17, 36, 61, 0.08)",
                  "& .MuiLinearProgress-bar": {
                    borderRadius: 999,
                    background: "linear-gradient(90deg, #1f6f52 0%, #11243d 100%)",
                  },
                }}
              />
              <Stack direction={{ xs: "column", md: "row" }} spacing={1.5} flexWrap="wrap">
                <Typography sx={{ color: "#5f6d7d" }}>
                  Files processed: {processedFiles}/{totalFiles || "?"}
                </Typography>
                <Typography sx={{ color: "#5f6d7d" }}>Successful: {successfulFiles}</Typography>
                <Typography sx={{ color: "#5f6d7d" }}>Failed: {failedFiles}</Typography>
                {currentFile ? (
                  <Typography sx={{ color: "#11243d", fontWeight: 600 }}>
                    Current file: {currentFile}
                  </Typography>
                ) : null}
                {totalPages > 0 ? (
                  <Typography sx={{ color: "#5f6d7d" }}>
                    Current PDF pages: {processedPages}/{totalPages}
                  </Typography>
                ) : null}
              </Stack>
              {jobStatus?.excel_output_dir ? (
                <Typography sx={{ color: "#5f6d7d", fontSize: 14 }}>
                  Excel output: {jobStatus.excel_output_dir}
                </Typography>
              ) : null}
              {jobStatus?.processed_pdf_dir ? (
                <Typography sx={{ color: "#5f6d7d", fontSize: 14 }}>
                  Processed PDFs: {jobStatus.processed_pdf_dir}
                </Typography>
              ) : null}
            </Stack>
          ) : null}
          {error ? <Alert severity="error">{error}</Alert> : null}
        </Stack>
      </CardContent>
    </Card>
  );
}
