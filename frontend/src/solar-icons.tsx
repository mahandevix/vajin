import type { ReactNode, SVGProps } from "react"

// Solar by 480 Design, CC BY 4.0. See THIRD_PARTY_NOTICES.md.
type IconProps = SVGProps<SVGSVGElement> & { size?: number; weight?: "linear" | "line-duotone" }

function solar(drawing: ReactNode) {
  return function SolarIcon({ size = 20, weight = "linear", ...props }: IconProps) {
    return <svg width={size} height={size} viewBox="0 0 24 24" fill="none"
      strokeWidth="1.5" data-solar-weight={weight} aria-hidden="true" focusable="false" {...props}>{drawing}</svg>
  }
}

export const MusicIcon = solar(<g stroke="currentColor" strokeLinecap="round" strokeLinejoin="round">
  <path d="M9 17V6L21 3V14M9 10L21 7" />
  <ellipse cx="6" cy="17" rx="3" ry="2.5" />
  <ellipse cx="18" cy="14" rx="3" ry="2.5" />
</g>)

export const BookIcon = solar(<g stroke="currentColor" strokeLinecap="round" strokeLinejoin="round">
  <path d="M12 6C9.3 4 6.4 3.5 3 4.5v14c3.4-1 6.3-.5 9 1.5 2.7-2 5.6-2.5 9-1.5v-14C17.6 3.5 14.7 4 12 6Z" />
  <path d="M12 6v14M6 9c1.2-.1 2.3.2 3.5.8M14.5 9.8c1.2-.6 2.3-.9 3.5-.8" data-solar-secondary="" />
</g>)

export const CheckIcon = solar(
  <path d="m5 12 4 4L19 6" strokeLinecap="round" strokeLinejoin="round" stroke="currentColor" />
)

export const HelpIcon = solar(<g stroke="currentColor" strokeLinecap="round" strokeLinejoin="round">
  <circle cx="12" cy="12" r="9" />
  <path d="M9.5 9.5a2.5 2.5 0 1 1 4.2 1.8c-1 .9-1.7 1.1-1.7 2.7M12 17h.01" />
</g>)

export const GlobeIcon = solar(<g stroke="currentColor" strokeLinecap="round">
  <circle cx="12" cy="12" r="9" />
  <ellipse cx="12" cy="12" rx="4" ry="9" />
  <path d="M3 12h18" />
</g>)

export const ChipIcon = solar(<g stroke="currentColor" strokeLinecap="round" strokeLinejoin="round">
  <rect x="5" y="5" width="14" height="14" rx="3" />
  <rect x="9" y="9" width="6" height="6" rx="1" />
  <path d="M9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3m14-6h3m-3 6h3" />
</g>)

export const DatabaseIcon = solar(<g stroke="currentColor" strokeLinecap="round" strokeLinejoin="round">
  <ellipse cx="12" cy="6" rx="8" ry="3" />
  <path d="M4 6v12c0 1.7 3.6 3 8 3s8-1.3 8-3V6M4 12c0 1.7 3.6 3 8 3s8-1.3 8-3" />
</g>)

export const DownIcon = solar(<>
  <g transform="rotate(90 12 12)">
  <path d="M9 5L15 12L9 19" strokeLinecap="round" strokeLinejoin="round" stroke="currentColor" data-solar-secondary="" />
  <path data-solar-duotone-detail="" d="M12 8.5L15 12L9 19" strokeLinecap="round" strokeLinejoin="round" stroke="currentColor" />
  </g>
</>)

export const DownloadIcon = solar(<g stroke="currentColor" strokeLinecap="round" strokeLinejoin="round">
  <path d="M3 15C3 17.8284 3 19.2426 3.87868 20.1213C4.75736 21 6.17157 21 9 21H15C17.8284 21 19.2426 21 20.1213 20.1213C21 19.2426 21 17.8284 21 15" />
  <path d="M12 3V16M12 16L16 11.625M12 16L8 11.625" />
</g>)

export const FlagIcon = solar(<>
  <path d="M5 4.00004L7.47067 3.50591C9.1212 3.1758 10.8321 3.33288 12.3949 3.95801L12.5986 4.03947C14.1597 4.66393 15.878 4.78055 17.5092 4.37274C18.2665 4.18343 19 4.75617 19 5.53673V12.9038C19 13.548 18.5615 14.1097 17.9364 14.2659L17.722 14.3195C15.9524 14.7619 14.0885 14.6354 12.3949 13.958C10.8321 13.3329 9.1212 13.1758 7.47067 13.5059L5 14" strokeLinecap="round" stroke="currentColor" data-solar-secondary="" />
  <path d="M5 22V14V4V2" strokeLinecap="round" stroke="currentColor" />
</>)

export const HistoryIcon = solar(<>
  <circle cx="12" cy="12" r="10" strokeLinecap="round" stroke="currentColor" data-solar-secondary="" />
  <path d="M12 8V12L14.5 14.5" strokeLinecap="round" strokeLinejoin="round" stroke="currentColor" />
</>)

export const VoiceIcon = solar(<>
  <path d="M20 17.5C20 19.9853 20 22 12 22C4 22 4 19.9853 4 17.5C4 15.0147 7.58172 13 12 13C16.4183 13 20 15.0147 20 17.5Z" strokeLinecap="round" stroke="currentColor" data-solar-secondary="" />
  <circle cx="12" cy="6" r="4" strokeLinecap="round" stroke="currentColor" />
</>)

export const SettingsIcon = solar(<>
  <path d="M12.0005 2C12.9324 2 13.3983 2 13.7658 2.15224C14.2559 2.35523 14.6452 2.74458 14.8482 3.23463C14.9409 3.45833 14.9772 3.71848 14.9914 4.09794C15.0122 4.65566 15.2982 5.17191 15.7816 5.45096C16.2649 5.73002 16.855 5.71959 17.3484 5.4588C17.6841 5.28136 17.9276 5.18269 18.1676 5.15109C18.6935 5.08185 19.2254 5.22436 19.6462 5.54727C19.9618 5.78945 20.1948 6.19297 20.6607 7C21.1267 7.80703 21.3596 8.21055 21.4116 8.60497C21.4808 9.13087 21.3383 9.66273 21.0154 10.0835C20.868 10.2757 20.6608 10.4371 20.3392 10.6392C19.8667 10.9361 19.5626 11.4418 19.5626 11.9999C19.5626 12.558 19.8666 13.0639 20.3392 13.3608C20.6607 13.5628 20.8679 13.7243 21.0153 13.9164C21.3382 14.3372 21.4807 14.8691 21.4115 15.395C21.3595 15.7894 21.1266 16.1929 20.6606 16.9999C20.1947 17.807 19.9617 18.2105 19.6461 18.4527C19.2253 18.7756 18.6934 18.9181 18.1675 18.8488C17.9275 18.8172 17.6841 18.7186 17.3484 18.5412C16.8549 18.2804 16.2648 18.2699 15.7815 18.549C15.2982 18.8281 15.0122 19.3443 14.9914 19.902C14.9772 20.2815 14.9409 20.5417 14.8482 20.7654C14.6452 21.2554 14.2559 21.6448 13.7658 21.8478C13.3983 22 12.9324 22 12.0005 22C11.0686 22 10.6027 22 10.2351 21.8478C9.74505 21.6448 9.35571 21.2554 9.15272 20.7654C9.06006 20.5417 9.0238 20.2815 9.0096 19.9021C8.98874 19.3443 8.70273 18.8281 8.21939 18.549C7.73605 18.27 7.14596 18.2804 6.65253 18.5412C6.31681 18.7186 6.07338 18.8173 5.83333 18.8489C5.30743 18.9181 4.77557 18.7756 4.35475 18.4527C4.03913 18.2106 3.80616 17.807 3.34022 17C2.87428 16.193 2.64131 15.7894 2.58938 15.395C2.52015 14.8691 2.66266 14.3373 2.98557 13.9165C3.13297 13.7244 3.34013 13.5629 3.66167 13.3608C4.13424 13.0639 4.43832 12.5581 4.43835 12C4.43838 11.4419 4.13429 10.936 3.66167 10.639C3.34019 10.437 3.13305 10.2756 2.98566 10.0835C2.66276 9.66266 2.52025 9.1308 2.58948 8.60491C2.64141 8.21048 2.87438 7.80697 3.34032 6.99993C3.80626 6.1929 4.03923 5.78938 4.35485 5.5472C4.77567 5.22429 5.30753 5.08178 5.83342 5.15102C6.07349 5.18262 6.31693 5.2813 6.65268 5.45876C7.14608 5.71954 7.73612 5.72996 8.21943 5.45093C8.70274 5.17189 8.98875 4.65568 9.0096 4.09799C9.02379 3.7185 9.06005 3.45834 9.15272 3.23463C9.35571 2.74458 9.74505 2.35523 10.2351 2.15224C10.6027 2 11.0686 2 12.0005 2Z" strokeLinecap="round" stroke="currentColor" data-solar-secondary="" />
  <circle cx="12" cy="12" r="3" strokeLinecap="round" stroke="currentColor" />
</>)

export const EditorIcon = solar(<>
  <path d="M16.415 17.9741C16.2065 18.6126 15.8399 19.1902 15.347 19.6519C14.6157 20.3368 13.4881 20.6389 11.2331 21.2432C8.97798 21.8474 7.85044 22.1495 6.87466 21.922C6.10421 21.7424 5.40432 21.3383 4.86351 20.7609C4.17859 20.0296 3.87647 18.9021 3.27222 16.647L2.75458 14.7151C2.15033 12.46 1.84821 11.3325 2.07573 10.3567C2.25537 9.58627 2.65945 8.88638 3.23687 8.34557C3.96815 7.66065 5.09569 7.35853 7.35077 6.75428L7.3508 6.75427C7.77742 6.63996 8.16369 6.53646 8.51621 6.44531" strokeLinecap="round" stroke="currentColor" data-solar-secondary="" />
  <path d="M11 12.8977L13.8978 13.6742" strokeLinecap="round" stroke="currentColor" data-solar-secondary="" />
  <path d="M20.8293 10.7154L20.3116 12.6473C19.7074 14.9024 19.4052 16.0299 18.7203 16.7612C18.1795 17.3386 17.4796 17.7427 16.7092 17.9223C16.6129 17.9448 16.5152 17.9621 16.415 17.9744C15.4999 18.0873 14.3834 17.7881 12.3508 17.2435L12.3508 17.2435C10.0957 16.6392 8.96815 16.3371 8.23687 15.6522C7.65945 15.1114 7.25537 14.4115 7.07573 13.641C6.84821 12.6652 7.15033 11.5377 7.75458 9.28263L8.27222 7.35077L8.27227 7.35057C8.35915 7.02633 8.43979 6.7254 8.51621 6.44561C8.97128 4.77957 9.27709 3.86298 9.86351 3.23687C10.4043 2.65945 11.1042 2.25537 11.8747 2.07573C12.8504 1.84821 13.978 2.15033 16.2331 2.75458C18.4881 3.35883 19.6157 3.66095 20.347 4.34587C20.9244 4.88668 21.3285 5.58657 21.5081 6.35703C21.7356 7.3328 21.4335 8.46034 20.8293 10.7154Z" strokeLinecap="round" stroke="currentColor" />
  <path d="M11.7773 10L16.607 11.2941" strokeLinecap="round" stroke="currentColor" />
</>)

export const PlayIcon = solar(<>
  <path d="M3 5.0329L3 18.9671C3 21.2763 5.53435 22.736 7.59662 21.6145L20.4086 14.6474C22.5305 13.4935 22.5305 10.5065 20.4086 9.35258L7.59661 2.38548C5.53435 1.26402 3 2.72368 3 5.0329Z" strokeLinecap="round" stroke="currentColor" data-solar-secondary="" />
  <path data-solar-duotone-detail="" d="M22 12C22 10.9648 21.4695 9.92953 20.4086 9.35258L7.59661 2.38548C5.53435 1.26402 3 2.72368 3 5.0329V12" strokeLinecap="round" stroke="currentColor" />
</>)

export const AddIcon = solar(<>
  <circle cx="12" cy="12" r="10" strokeLinecap="round" stroke="currentColor" data-solar-secondary="" />
  <path d="M15 12L12 12M12 12L9 12M12 12L12 9M12 12L12 15" strokeLinecap="round" stroke="currentColor" />
</>)

export const RepeatIcon = solar(<>
  <path d="M15 21L13 19H15C18.866 19 22 15.866 22 12C22 8.13401 18.866 5 15 5H14.5" strokeLinecap="round" strokeLinejoin="round" stroke="currentColor" data-solar-secondary="" />
  <path d="M9.5 19H9.00028C5.13428 19 2 15.866 2 12C2 8.13401 5.13401 5 9 5H11L9 3" strokeLinecap="round" strokeLinejoin="round" stroke="currentColor" />
</>)
