import { useId } from "react";

interface BrandMarkProps {
  size?: number;
  variant?: "tile" | "circle";
  className?: string;
}

export function BrandMark({ size = 36, variant = "tile", className = "" }: BrandMarkProps) {
  const gradId = useId();
  const isCircle = variant === "circle";

  return (
    <svg
      xmlns="http://www.w3.org/2000/svg"
      viewBox="0 0 64 64"
      width={size}
      height={size}
      fill="none"
      role="img"
      aria-label="Dellivery NDR Rescue"
      className={className}
    >
      <defs>
        <linearGradient id={gradId} x1="8" y1="6" x2="56" y2="58" gradientUnits="userSpaceOnUse">
          <stop offset="0%" stopColor={isCircle ? "#128C7E" : "#0F766E"} />
          <stop offset="100%" stopColor="#075E54" />
        </linearGradient>
      </defs>

      {isCircle ? (
        <>
          <circle cx="32" cy="32" r="30" fill={`url(#${gradId})`} />
          <circle cx="32" cy="32" r="29.25" stroke="#99F6E4" strokeOpacity="0.28" strokeWidth="1.5" />
        </>
      ) : (
        <>
          <rect x="2" y="2" width="60" height="60" rx="15" fill={`url(#${gradId})`} />
          <rect
            x="2.75"
            y="2.75"
            width="58.5"
            height="58.5"
            rx="14.25"
            stroke="#5EEAD4"
            strokeOpacity="0.22"
            strokeWidth="1.5"
          />
        </>
      )}

      <path
        d="M32 13L50 22.8V41.2L32 51L14 41.2V22.8L32 13Z"
        fill="#FFFFFF"
        fillOpacity="0.12"
        stroke="#FFFFFF"
        strokeWidth="3.2"
        strokeLinejoin="round"
      />
      <path d="M32 13L50 22.8L32 32.6L14 22.8L32 13Z" fill="#FFFFFF" fillOpacity="0.09" />
      <path
        d="M14 22.8L32 32.6L50 22.8M32 32.6V51"
        stroke="#FFFFFF"
        strokeWidth="3.2"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
      <path d="M23 17.9L41 27.7" stroke="#99F6E4" strokeWidth="2.6" strokeLinecap="round" />

      <circle cx="46.5" cy="46.5" r="11" fill="#075E54" />
      <circle cx="46.5" cy="46.5" r="9" fill="#34D399" />
      <path
        d="M42.3 46.6L45.2 49.5L50.8 43.7"
        stroke="#064E3B"
        strokeWidth="3"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}
