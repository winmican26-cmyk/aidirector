const MAX_UPLOAD_BYTES = 2_200_000_000;

const MIME_BY_EXTENSION: Record<string, string> = {
  mp4: "video/mp4",
  mov: "video/quicktime",
  mkv: "video/x-matroska",
};

export function getVideoValidationError(file: File): string | null {
  const extension = file.name.split(".").pop()?.toLowerCase() ?? "";
  const expectedType = MIME_BY_EXTENSION[extension];
  if (!expectedType) return "Unsupported video format. Choose an MP4, MOV, or MKV file.";
  if (file.size <= 0 || file.size > MAX_UPLOAD_BYTES) {
    return "Video must be larger than 0 bytes and no larger than 2.2 GB.";
  }
  if (file.type && !file.type.startsWith("video/")) {
    return "The selected file is not a video.";
  }
  if (file.type && file.type !== expectedType && !(extension === "mkv" && file.type === "video/mkv")) {
    return `The selected file type does not match its .${extension} extension.`;
  }
  return null;
}

export function getVideoContentType(file: File): string {
  const extension = file.name.split(".").pop()?.toLowerCase() ?? "";
  return MIME_BY_EXTENSION[extension] ?? file.type ?? "video/mp4";
}
