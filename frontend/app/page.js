"use client";

import { useEffect, useState } from "react";
import { Box, Container, Stack } from "@mui/material";

import FolderStatusCard from "../components/FolderStatusCard";
import FolderSummaryCard from "../components/FolderSummaryCard";
import FolderUploadCard from "../components/FolderUploadCard";
import SummaryCard from "../components/SummaryCard";
import StatusCard from "../components/StatusCard";
import UploadCard from "../components/UploadCard";
import {
  createFolderExtractionJob,
  createExtractionJob,
  downloadExtractionJob,
  getFolderExtractionJob,
  getExtractionJob,
  pickFolderPath,
} from "../lib/api";

const POLL_INTERVAL_MS = 600;

export default function HomePage() {
  const [file, setFile] = useState(null);
  const [summary, setSummary] = useState(null);
  const [isExtracting, setIsExtracting] = useState(false);
  const [isDownloading, setIsDownloading] = useState(false);
  const [statusText, setStatusText] = useState("");
  const [error, setError] = useState("");
  const [jobId, setJobId] = useState("");
  const [jobStatus, setJobStatus] = useState(null);
  const [folderPath, setFolderPath] = useState("");
  const [folderJobId, setFolderJobId] = useState("");
  const [folderJobStatus, setFolderJobStatus] = useState(null);
  const [folderStatusText, setFolderStatusText] = useState("");
  const [folderError, setFolderError] = useState("");
  const [isFolderProcessing, setIsFolderProcessing] = useState(false);
  const [isPickingFolder, setIsPickingFolder] = useState(false);
  const loading = isExtracting || isDownloading;
  const folderLoading = isFolderProcessing || isPickingFolder;

  useEffect(() => {
    if (!jobId || !isExtracting || jobStatus?.status === "completed") {
      return undefined;
    }

    let cancelled = false;
    let timeoutId;

    const poll = async () => {
      try {
        const data = await getExtractionJob(jobId);
        if (cancelled) {
          return;
        }
        setJobStatus(data);
        setStatusText(data.status_text || "Processing PDF...");

        if (data.status === "completed") {
          setSummary(data.summary || null);
          setIsExtracting(false);
          return;
        }

        if (data.status === "failed") {
          setError(data.error || "Extraction failed. Check the backend logs for details.");
          setIsExtracting(false);
          return;
        }

        timeoutId = window.setTimeout(poll, POLL_INTERVAL_MS);
      } catch (err) {
        if (cancelled) {
          return;
        }
        setError(
          err?.response?.data?.detail ||
            err?.message ||
            "Unable to fetch extraction progress."
        );
        setIsExtracting(false);
      }
    };

    poll();

    return () => {
      cancelled = true;
      if (timeoutId) {
        window.clearTimeout(timeoutId);
      }
    };
  }, [jobId, isExtracting, jobStatus?.status]);

  useEffect(() => {
    if (!folderJobId || !isFolderProcessing || folderJobStatus?.status === "completed") {
      return undefined;
    }

    let cancelled = false;
    let timeoutId;

    const poll = async () => {
      try {
        const data = await getFolderExtractionJob(folderJobId);
        if (cancelled) {
          return;
        }
        setFolderJobStatus(data);
        setFolderStatusText(data.status_text || "Processing folder...");

        if (data.status === "completed") {
          setIsFolderProcessing(false);
          return;
        }

        if (data.status === "failed") {
          setFolderError(
            data.error || "Folder processing failed. Check the backend logs for details."
          );
          setIsFolderProcessing(false);
          return;
        }

        timeoutId = window.setTimeout(poll, POLL_INTERVAL_MS);
      } catch (err) {
        if (cancelled) {
          return;
        }
        setFolderError(
          err?.response?.data?.detail ||
            err?.message ||
            "Unable to fetch folder processing progress."
        );
        setIsFolderProcessing(false);
      }
    };

    poll();

    return () => {
      cancelled = true;
      if (timeoutId) {
        window.clearTimeout(timeoutId);
      }
    };
  }, [folderJobId, isFolderProcessing, folderJobStatus?.status]);

  const handleFileChange = (event) => {
    const selected = event.target.files?.[0] || null;
    setFile(selected);
    setSummary(null);
    setError("");
    setJobId("");
    setJobStatus(null);
    setStatusText(selected ? "PDF ready for analysis." : "");
  };

  const handleExtract = async () => {
    if (!file) {
      return;
    }
    setIsExtracting(true);
    setError("");
    setSummary(null);
    setJobId("");
    setJobStatus(null);
    setStatusText("Uploading PDF and starting extraction job...");
    try {
      const job = await createExtractionJob(file);
      setJobId(job.job_id);
      setJobStatus(job);
      setStatusText(job.status_text || "Extraction job started.");
    } catch (err) {
      setError(
        err?.response?.data?.detail ||
          err?.message ||
          "Extraction failed. Check the backend logs for details."
      );
      setStatusText("");
      setIsExtracting(false);
    }
  };

  const handleDownload = async () => {
    if (!jobId || jobStatus?.status !== "completed") {
      return;
    }
    setIsDownloading(true);
    setError("");
    setStatusText("Downloading Excel file...");
    try {
      const { blob, filename } = await downloadExtractionJob(jobId, file?.name);
      const url = window.URL.createObjectURL(
        new Blob([blob], {
          type: "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        })
      );
      const link = document.createElement("a");
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
      setStatusText("Excel download started.");
    } catch (err) {
      setError(
        err?.response?.data?.detail ||
          err?.message ||
          "Excel generation failed. Check the backend logs for details."
      );
      setStatusText("");
    } finally {
      setIsDownloading(false);
    }
  };

  const handleProcessFolder = async () => {
    if (!folderPath.trim()) {
      return;
    }
    setIsFolderProcessing(true);
    setFolderError("");
    setFolderJobId("");
    setFolderJobStatus(null);
    setFolderStatusText("Starting folder processing job...");
    try {
      const job = await createFolderExtractionJob(folderPath.trim());
      setFolderJobId(job.job_id);
      setFolderJobStatus(job);
      setFolderStatusText(job.status_text || "Folder processing job started.");
    } catch (err) {
      setFolderError(
        err?.response?.data?.detail ||
          err?.message ||
          "Folder processing failed. Check the backend logs for details."
      );
      setFolderStatusText("");
      setIsFolderProcessing(false);
    }
  };

  const handlePickFolder = async () => {
    setIsPickingFolder(true);
    setFolderError("");
    try {
      const result = await pickFolderPath();
      setFolderPath(result.folder_path || "");
      setFolderStatusText(result.folder_path ? "Folder selected." : "");
    } catch (err) {
      const message =
        err?.response?.data?.detail ||
        err?.message ||
        "Unable to open the folder picker.";
      if (message !== "Folder selection was cancelled.") {
        setFolderError(message);
      }
    } finally {
      setIsPickingFolder(false);
    }
  };

  return (
    <Box
      sx={{
        minHeight: "100vh",
        py: { xs: 4, md: 8 },
        background:
          "radial-gradient(circle at top left, rgba(209, 124, 72, 0.22), transparent 28%), linear-gradient(180deg, #f6f1e7 0%, #f0ebe2 40%, #f7f4ef 100%)",
      }}
    >
      <Container maxWidth="lg">
        <Stack spacing={3.5}>
          <UploadCard
            file={file}
            loading={loading}
            onFileChange={handleFileChange}
            onExtract={handleExtract}
            onDownload={handleDownload}
            canDownload={Boolean(jobStatus?.download_ready)}
          />
          <FolderUploadCard
            folderPath={folderPath}
            loading={folderLoading}
            onPickFolder={handlePickFolder}
            onProcessFolder={handleProcessFolder}
          />
          <StatusCard
            loading={loading}
            statusText={statusText}
            error={error}
            jobStatus={jobStatus}
          />
          <FolderStatusCard
            loading={folderLoading}
            statusText={folderStatusText}
            error={folderError}
            jobStatus={folderJobStatus}
          />
          <SummaryCard summary={summary} />
          <FolderSummaryCard jobStatus={folderJobStatus} />
        </Stack>
      </Container>
    </Box>
  );
}
