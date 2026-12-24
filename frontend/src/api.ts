import type {
  ApplicationDetail,
  DashboardPayload,
  ProfileItem,
  SampleForm,
  SupportingSample,
  User,
} from "./types";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let res: Response;
  try {
    res = await fetch(path, {
      credentials: "include",
      cache: "no-store",
      ...init,
      headers: {
        ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
        ...(init?.headers || {}),
      },
    });
  } catch {
    throw new Error(
      "Could not reach the FormPilot server. Please check that the server is running and try again."
    );
  }
  const text = await res.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }
  if (!res.ok) {
    if (res.status === 401 && !path.startsWith("/api/auth/")) {
      const next = encodeURIComponent(window.location.pathname + window.location.search);
      if (!window.location.pathname.startsWith("/login")) {
        window.location.href = `/login?next=${next}`;
      }
      throw new Error("Your session has expired. Please sign in again.");
    }
    const detail =
      typeof data === "object" && data !== null && "detail" in data
        ? String((data as { detail: unknown }).detail)
        : `Request failed (${res.status})`;
    throw new Error(detail);
  }
  return data as T;
}

export const api = {
  getMe: () => request<{ authenticated: boolean; user: User | null }>("/api/auth/me"),
  register: (payload: {
    full_name: string;
    email: string;
    password: string;
    phone_number?: string;
    city?: string;
  }) =>
    request<{ user: User }>("/api/auth/register", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  login: (payload: { email: string; password: string }) =>
    request<{ user: User }>("/api/auth/login", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  demoLogin: () => request<{ user: User }>("/api/auth/demo-login", { method: "POST" }),
  logout: () => request<{ status: string }>("/api/auth/logout", { method: "POST" }),
  deleteAccount: () => request<{ status: string }>("/api/auth/account", { method: "DELETE" }),
  getAuditLogs: () =>
    request<{ id: string; action: string; resource_id: string; outcome: string; created_at: string }[]>(
      "/api/audit-logs"
    ),

  getDashboard: () => request<DashboardPayload>("/api/dashboard"),
  getSamples: () => request<SampleForm[]>("/api/samples"),
  getSupportingSamples: () => request<SupportingSample[]>("/api/supporting-samples"),

  uploadSupportingDocument: (appId: string, docType: string, file: File, consentGranted: boolean) => {
    const fd = new FormData();
    fd.append("doc_type", docType);
    fd.append("consent_granted", String(consentGranted));
    fd.append("file", file);
    return request<ApplicationDetail>(`/api/applications/${encodeURIComponent(appId)}/documents/upload`, {
      method: "POST",
      body: fd,
    });
  },

  uploadSupportingSample: (appId: string, sampleName: string, docType: string, consentGranted: boolean) =>
    request<ApplicationDetail>(
      `/api/applications/${encodeURIComponent(appId)}/documents/from-sample/${encodeURIComponent(sampleName)}?doc_type=${encodeURIComponent(docType)}&consent_granted=${consentGranted ? "true" : "false"}`,
      { method: "POST" }
    ),

  deleteSupportingDocument: (appId: string, supId: string) =>
    request<ApplicationDetail>(
      `/api/applications/${encodeURIComponent(appId)}/documents/${encodeURIComponent(supId)}`,
      { method: "DELETE" }
    ),

  applyMappedField: (appId: string, fieldId: string) =>
    request<ApplicationDetail>(
      `/api/applications/${encodeURIComponent(appId)}/apply-mapping/${encodeURIComponent(fieldId)}`,
      { method: "POST" }
    ),

  autoFillAllMatched: (appId: string) =>
    request<ApplicationDetail & { auto_filled_count: number }>(
      `/api/applications/${encodeURIComponent(appId)}/auto-fill-all`,
      { method: "POST" }
    ),

  saveAnswersToAccount: (appId: string) =>
    request<{ status: string; saved_count: number }>(
      `/api/applications/${encodeURIComponent(appId)}/save-to-account`,
      { method: "POST" }
    ),

  uploadApplicationWithProgress: (
    file: File,
    title: string,
    onProgress: (percent: number) => void
  ): Promise<ApplicationDetail> =>
    new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      const url = title.trim()
        ? `/api/applications/upload?title=${encodeURIComponent(title.trim())}`
        : "/api/applications/upload";
      xhr.open("POST", url);
      xhr.withCredentials = true;
      xhr.timeout = 180000;

      xhr.upload.onprogress = (evt) => {
        if (evt.lengthComputable) {
          onProgress(Math.min(95, Math.round((evt.loaded / evt.total) * 100)));
        }
      };

      xhr.onload = () => {
        onProgress(100);
        if (xhr.status === 401) {
          const next = encodeURIComponent(window.location.pathname + window.location.search);
          window.location.href = `/login?next=${next}`;
          reject(new Error("Your session has expired. Please sign in again."));
          return;
        }
        try {
          const parsed = JSON.parse(xhr.responseText || "{}");
          if (xhr.status >= 200 && xhr.status < 300) {
            resolve(parsed as ApplicationDetail);
          } else {
            reject(new Error(parsed.detail || `Upload failed (${xhr.status})`));
          }
        } catch {
          reject(new Error(`Upload failed (${xhr.status})`));
        }
      };

      xhr.ontimeout = () =>
        reject(new Error("Document processing timed out. Please try a clearer or smaller file."));
      xhr.onerror = () =>
        reject(new Error("Could not connect to the FormPilot server while uploading."));
      const formData = new FormData();
      formData.append("file", file);
      xhr.send(formData);
    }),

  createFromSample: (sampleName: string) =>
    request<ApplicationDetail>(`/api/applications/from-sample/${encodeURIComponent(sampleName)}`, {
      method: "POST",
    }),

  getApplication: (appId: string) =>
    request<ApplicationDetail>(`/api/applications/${encodeURIComponent(appId)}`),

  deleteApplication: (appId: string) =>
    request<{ status: string }>(`/api/applications/${encodeURIComponent(appId)}`, {
      method: "DELETE",
    }),

  correctField: (
    appId: string,
    fieldId: string,
    payload: {
      extracted_text?: string;
      field_type?: string;
      required_status?: string;
      review_status?: string;
      note?: string;
    }
  ) =>
    request<ApplicationDetail>(
      `/api/applications/${encodeURIComponent(appId)}/fields/${encodeURIComponent(fieldId)}`,
      {
        method: "PATCH",
        body: JSON.stringify(payload),
      }
    ),

  addManualField: (
    appId: string,
    payload: {
      original_label: string;
      field_type: string;
      required_status: string;
      extracted_text: string;
      page_number: number;
      note: string;
    }
  ) =>
    request<ApplicationDetail>(`/api/applications/${encodeURIComponent(appId)}/fields`, {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  saveAnswers: (
    appId: string,
    answers: Record<string, { value: string; confirmed: boolean }>
  ) =>
    request<ApplicationDetail>(`/api/applications/${encodeURIComponent(appId)}/answers`, {
      method: "PUT",
      body: JSON.stringify({ answers }),
    }),

  verifyApplication: (appId: string) =>
    request<ApplicationDetail>(`/api/applications/${encodeURIComponent(appId)}/verify`, {
      method: "POST",
    }),

  getFillReport: (appId: string) =>
    request<{
      original_preserved: boolean;
      source_file: string;
      original_page_count: number;
      output_page_count: number;
      page_dimensions_preserved: boolean;
      placed_count: number;
      widget_count: number;
      unchanged_count: number;
      unplaced_fields: { field_id: string; label: string; page_number: number; reason: string }[];
      overflow_warnings: { field_id: string; label: string; page_number: number; reason: string }[];
      limitation_message: string | null;
    }>(`/api/applications/${encodeURIComponent(appId)}/fill-report`),

  getProfile: () => request<{ user: User; items: ProfileItem[] }>("/api/profile"),

  upsertProfileItem: (payload: {
    field_key?: string;
    label: string;
    value: string;
    category: string;
    allow_sensitive?: boolean;
  }) =>
    request<ProfileItem>("/api/profile", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),

  deleteProfileItem: (fieldKey: string) =>
    request<{ status: string }>(`/api/profile/${encodeURIComponent(fieldKey)}`, {
      method: "DELETE",
    }),

  extractProfileDocument: (file: File, consentGranted: boolean) => {
    const fd = new FormData();
    fd.append("consent_granted", String(consentGranted));
    fd.append("file", file);
    return request<{
      detected_doc_type: string;
      avg_confidence: number;
      suggestions: {
        field_key: string;
        label: string;
        value: string;
        category: string;
        confidence: number;
        page_number: number;
      }[];
      skipped_sensitive: string[];
      warnings: string[];
    }>("/api/profile/extract-document", {
      method: "POST",
      body: fd,
    });
  },
};
