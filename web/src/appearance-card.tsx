import { useTranslation } from "react-i18next";

import { Card } from "./components";
import { THEMES, useTheme } from "./theme";

/** Light, dark, or as the device is set. This browser's own choice, so anyone can change it,
 * admin or not. */
export function AppearanceCard() {
  const { t } = useTranslation();
  const [theme, setTheme] = useTheme();
  return (
    <Card title={t("appearance.title")}>
      <fieldset>
        <legend className="sr-only">{t("appearance.theme")}</legend>
        <div className="segmented">
          {THEMES.map((option) => (
            <label key={option}>
              <input
                type="radio"
                name="theme"
                value={option}
                checked={theme === option}
                onChange={() => setTheme(option)}
              />
              {t(`appearance.${option}`)}
            </label>
          ))}
        </div>
      </fieldset>
      <p className="text-sm text-muted">{t("appearance.what")}</p>
    </Card>
  );
}
