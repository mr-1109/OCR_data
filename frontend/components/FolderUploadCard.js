"use client";

import DriveFolderUploadOutlinedIcon from "@mui/icons-material/DriveFolderUploadOutlined";
import {
  Box,
  Button,
  Card,
  CardContent,
  Chip,
  Stack,
  Typography,
} from "@mui/material";

export default function FolderUploadCard({
  folderPath,
  loading,
  onPickFolder,
  onProcessFolder,
}) {
  return (
    <Card
      sx={{
        borderRadius: 4,
        border: "1px solid rgba(17, 36, 61, 0.10)",
        boxShadow: "0 20px 44px rgba(17, 36, 61, 0.08)",
        background:
          "linear-gradient(180deg, rgba(255,255,255,0.95) 0%, rgba(244,248,245,0.98) 100%)",
      }}
    >
      <CardContent sx={{ p: { xs: 3, md: 4 } }}>
        <Stack spacing={2.5}>
          <Box>
            <Typography variant="h5" sx={{ fontWeight: 700, color: "#11243d", mb: 1 }}>
              Folder Processing
            </Typography>
            <Typography sx={{ color: "#49566a", maxWidth: 860 }}>
              Process every PDF in a local folder one by one. The app will create
              sibling folders named <code>_extracted_excel</code> and{" "}
              <code>_processed_pdf</code>, save each Excel with the original PDF name,
              and move successfully processed PDFs into the processed folder.
            </Typography>
          </Box>

          <Stack direction={{ xs: "column", md: "row" }} spacing={2} alignItems="stretch">
            <Button
              variant="contained"
              startIcon={<DriveFolderUploadOutlinedIcon />}
              disabled={loading}
              onClick={onPickFolder}
              sx={{
                minWidth: 220,
                borderRadius: 999,
                px: 3,
                py: 1.5,
                backgroundColor: "#2a5f9e",
                "&:hover": { backgroundColor: "#204976" },
              }}
            >
              Choose Folder
            </Button>
            <Button
              variant="contained"
              startIcon={<DriveFolderUploadOutlinedIcon />}
              disabled={!folderPath.trim() || loading}
              onClick={onProcessFolder}
              sx={{
                minWidth: 220,
                borderRadius: 999,
                px: 3,
                py: 1.5,
                backgroundColor: "#1f6f52",
                "&:hover": { backgroundColor: "#17543d" },
              }}
            >
              Process Folder
            </Button>
          </Stack>
          <Chip
            label={folderPath || "No folder selected"}
            sx={{
              maxWidth: "100%",
              justifyContent: "flex-start",
              fontSize: 14,
              height: "auto",
              "& .MuiChip-label": {
                display: "block",
                whiteSpace: "normal",
                paddingY: 1,
              },
            }}
          />
        </Stack>
      </CardContent>
    </Card>
  );
}
