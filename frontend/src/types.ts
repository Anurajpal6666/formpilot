export interface User {
  id: string;
  email: string;
  full_name: string;
  created_at: string;
}

export interface ProfileItem {
  id: string;
  field_key: string;
  label: string;
  value: string;
  category: string;
  updated_at?: string;
}

export interface PageAnalysis {
  page_number: number;
  page_type: "digital_text" | "scanned_image" | "hybrid" | "empty";
  extraction_method: string;
  char_count: number;
  avg_confidence: number;
  raw_text: string;
  preview_url: string | null;
  warnings: string[];
  preprocessing?: {
    applied_steps: string[];
    original_width: number;
    original_height: number;
    processed_width: number;
    processed_height: number;
    skew_angle_deg: number;
    blur_score: number;
    contrast_score: number;
    quality_warnings: string[];
  } | null;
}

export interface ExtractedField {
  field_id: string;
  field_name: string;
  original_label: string;
  field_type: string;
  required_status: "required" | "optional" | "uncertain";
  extracted_text: string;
  confidence_score: number;
  page_number: number;
  review_status:
    | "verified"
    | "needs_review"
    | "flagged_unreadable"
    | "flagged_ambiguous"
    | "flagged_missing"
    | "manually_corrected";
  source: string;
  flags: string[];
  ai_reasoning: string;
  interpretation_mode: string;
}

export interface DocumentResult {
  document_id: string;
  filename: string;
  file_type: string;
  file_size_bytes: number;
  interpretation_mode: string;
  summary: {
    total_pages: number;
    digital_pages: number;
    scanned_pages: number;
    total_fields: number;
    required_fields: number;
    optional_fields: number;
    uncertain_fields: number;
    needs_review_count: number;
    flagged_count: number;
    verified_count: number;
    manually_corrected_count: number;
    avg_confidence: number;
  };
  pages: PageAnalysis[];
  fields: ExtractedField[];
  warnings: string[];
}

export interface SmartQuestion {
  field_id: string;
  field_name: string;
  original_label: string;
  field_type: string;
  input_kind: string;
  options: string[];
  required_status: "required" | "optional" | "uncertain";
  page_number: number;
  extracted_text: string;
  current_value: string;
  confidence_score: number;
  review_status: string;
  flags: string[];
  confirmed: boolean;
  needs_ocr_confirmation: boolean;
  help_text: string;
  profile_suggestion: {
    field_key: string;
    label: string;
    value: string;
  } | null;
  canonical_key?: string;
  is_sensitive?: boolean;
  masked_value?: string;
  mapped_suggestion?: MappedSuggestion | null;
}

export interface RequestedDocument {
  doc_type: string;
  title: string;
  description: string;
  why_required?: string;
  what_to_upload?: string;
  privacy_note: string;
  required: boolean;
  helps_fill_fields: string[];
}

export interface SupportingDocument {
  id: string;
  requested_doc_type: string;
  detected_doc_type: string;
  filename: string;
  file_type: string;
  consent_granted: boolean;
  avg_confidence: number;
  status: "extracted" | "unreadable" | "needs_review";
  entities: {
    canonical_key: string;
    label: string;
    masked_value: string;
    is_sensitive: boolean;
    confidence: number;
    page_number: number;
  }[];
  warnings: string[];
  created_at: string;
}

export interface MappedSuggestion {
  value: string;
  masked_value: string;
  is_sensitive: boolean;
  source_doc_id: string;
  source_doc_name: string;
  source_doc_type: string;
  page_number: number;
  confidence: number;
}

export interface RequirementChecklist {
  items: {
    field_id: string;
    label: string;
    required_status: string;
    status: "verified" | "needs_confirmation" | "missing" | "optional_blank";
    has_suggestion: boolean;
    source_doc_name: string | null;
  }[];
  verified_count: number;
  missing_count: number;
  needs_confirmation_count: number;
  missing_message: string;
}

export interface SupportingSample {
  name: string;
  doc_type: string;
  file_type: string;
}

export interface VerificationIssue {
  category: string;
  severity: "error" | "warning";
  field_id: string;
  label: string;
  page_number: number;
  message: string;
  fix_route: "analysis" | "fill";
}

export interface VerificationReport {
  checked_at: string;
  ready_for_preview: boolean;
  blocking_count: number;
  warning_count: number;
  checks: {
    key: string;
    title: string;
    status: "pass" | "warning" | "fail";
    count: number;
  }[];
  issues: VerificationIssue[];
}

export interface ApplicationDetail {
  id: string;
  title: string;
  filename: string;
  file_type: string;
  document_id: string;
  status: string;
  created_at: string;
  updated_at: string;
  progress: {
    total_fields: number;
    answered_fields: number;
    required_total: number;
    required_answered: number;
    percent: number;
  };
  document: DocumentResult;
  requirements?: {
    basic_field_ids: string[];
    already_in_profile?: { field_id: string; label: string; canonical_key: string }[];
    still_needed?: { field_id: string; label: string; canonical_key: string }[];
    field_canonical_map: Record<string, string>;
    requested_documents: RequestedDocument[];
  };
  supporting_documents?: SupportingDocument[];
  mapped_suggestions?: Record<string, MappedSuggestion>;
  checklist?: RequirementChecklist;
  questions: SmartQuestion[];
  answers: Record<string, { value: string; confirmed: boolean; updated_at?: string }>;
  verification: VerificationReport | null;
}

export interface ApplicationSummaryItem {
  id: string;
  title: string;
  filename: string;
  file_type: string;
  status: string;
  total_fields: number;
  answered_fields: number;
  flagged_count: number;
  needs_review_count: number;
  avg_confidence: number;
  updated_at: string;
  created_at: string;
}

export interface DashboardPayload {
  stats: {
    total_applications: number;
    in_progress: number;
    ready_for_submission: number;
    saved_profile_items: number;
  };
  recent_applications: ApplicationSummaryItem[];
  saved_profile_preview: ProfileItem[];
}

export interface SampleForm {
  name: string;
  file_type: string;
  size_kb: string;
}
