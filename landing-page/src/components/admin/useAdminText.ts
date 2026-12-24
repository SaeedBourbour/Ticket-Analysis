"use client";

import { useLanguage } from "@/components/LanguageProvider";
import { adminCopy, type AdminText } from "./copy";

export function useAdminText(): AdminText {
  const { lang } = useLanguage();
  return adminCopy[lang];
}
