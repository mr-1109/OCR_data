import axios from "axios";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000";

export const api = axios.create({
  baseURL: API_BASE_URL,
  timeout: 30000,
});

export async function extractJson(file) {
  const formData = new FormData();
  formData.append("file", file);
  const response = await api.post("/extract-json", formData, {
    headers: {
      "Content-Type": "multipart/form-data",
    },
    timeout: 0,
  });
  return response.data;
}

export async function createExtractionJob(file) {
  const formData = new FormData();
  formData.append("file", file);
  const response = await api.post("/extract-jobs", formData, {
    headers: {
      "Content-Type": "multipart/form-data",
    },
    timeout: 0,
  });
  return response.data;
}

export async function getExtractionJob(jobId) {
  const response = await api.get(`/extract-jobs/${jobId}`, {
    timeout: 30000,
  });
  return response.data;
}

export async function createFolderExtractionJob(folderPath) {
  const response = await api.post(
    "/extract-folder-jobs",
    { folder_path: folderPath },
    {
      headers: {
        "Content-Type": "application/json",
      },
      timeout: 0,
    }
  );
  return response.data;
}

export async function getFolderExtractionJob(jobId) {
  const response = await api.get(`/extract-folder-jobs/${jobId}`, {
    timeout: 30000,
  });
  return response.data;
}

export async function pickFolderPath() {
  const response = await api.get("/extract-folder-picker", {
    timeout: 0,
  });
  return response.data;
}

export async function downloadExtractionJob(jobId, fallbackName) {
  const response = await api.get(`/extract-jobs/${jobId}/download`, {
    responseType: "blob",
    timeout: 0,
  });
  return {
    blob: response.data,
    filename: getFilenameFromDisposition(response.headers["content-disposition"], fallbackName),
  };
}

export async function extractExcel(file) {
  const formData = new FormData();
  formData.append("file", file);
  const response = await api.post("/extract", formData, {
    headers: {
      "Content-Type": "multipart/form-data",
    },
    responseType: "blob",
    timeout: 0,
  });
  return {
    blob: response.data,
    filename: getFilenameFromDisposition(response.headers["content-disposition"], file?.name),
  };
}

function getFilenameFromDisposition(contentDisposition, fallbackName) {
  const fallback = buildFallbackExcelName(fallbackName);
  if (!contentDisposition) {
    return fallback;
  }

  const utf8Match = contentDisposition.match(/filename\*=UTF-8''([^;]+)/i);
  if (utf8Match?.[1]) {
    try {
      return decodeURIComponent(utf8Match[1]);
    } catch {
      return utf8Match[1];
    }
  }

  const asciiMatch = contentDisposition.match(/filename="?([^"]+)"?/i);
  return asciiMatch?.[1] || fallback;
}

function buildFallbackExcelName(filename) {
  if (!filename) {
    return "extracted_voters.xlsx";
  }
  return filename.toLowerCase().endsWith(".pdf")
    ? `${filename.slice(0, -4)}.xlsx`
    : `${filename}.xlsx`;
}
