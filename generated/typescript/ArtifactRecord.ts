/* GENERATED from contracts/models; DO NOT EDIT. */

export type ArtifactRecord =
  | ResourceArtifact
  | DraftArtifact
  | ConfirmationArtifact
  | EvidenceArtifact
  | ConnectionArtifact
  | ExecutionArtifact
  | AttemptArtifact
  | BindingArtifact
  | ContentArtifactRecord
  | RecipeArtifact
  | ACLArtifact;
export type ContentHash = string;
export type CanonicalPath = string;
export type ContentHash1 = string;
export type DeviceId = string;
export type FileId = string;
export type Kind = "csv" | "manifest" | "duckdb";
export type ReadOnly = true;
export type RegisteredAt = string;
export type RegisteredBy = string;
export type ResourceId = string;
export type WorkspaceId = string;
export type RecordId = string;
export type RecordType = "resource_record";
export type WorkspaceId1 = string;
export type ContentHash2 = string;
export type ContentHash3 = string;
export type ContractIds = string[];
export type DimensionId = string;
export type EntityDomain = string[] | null;
export type ColumnId = string;
export type TableId = string;
export type Label = string;
export type Dimensions = CatalogDimension[];
export type DraftId = string;
export type SourceSnapshotId = string;
export type State = "draft" | "confirmed" | "published";
export type RecordId1 = string;
export type RecordType1 = "catalog_draft";
export type WorkspaceId2 = string;
export type ContentHash4 = string;
export type ContractIds1 = string[];
export type Decision = "confirm";
export type DraftHash = string;
export type DraftId1 = string;
export type EvidenceIds = string[];
export type Note = string;
export type ApprovedAt = string;
export type ApprovedBy = string;
export type RecordId2 = string;
export type RecordType2 = "confirmation_record";
export type WorkspaceId3 = string;
export type ContentHash5 = string;
export type ContentArtifactId = string;
export type ContentHash6 = string;
export type EvidenceId = string;
export type Kind1 = "manual_confirmation" | "full_scan" | "sample" | "definition";
export type ObservedAt = string;
export type Scope = string;
export type Visibility = "admin" | "authorized_metadata";
export type RecordId3 = string;
export type RecordType3 = "evidence_record";
export type WorkspaceId4 = string;
export type ContentHash7 = string;
export type Egress = "metadata_only" | "none";
export type Kind2 = "duckdb" | "csv_import";
export type LocationRef = string;
export type ObjectId = string;
export type Origin = "synthetic" | "user" | "public" | "derived";
export type Parents = string[];
export type Producer = string;
export type ReadOnly1 = true;
export type SampleLimit = number;
export type SchemaVersion = "openbi/connection_spec/v1";
/**
 * @minItems 1
 */
export type Scope1 = [ScopeEntry, ...ScopeEntry[]];
/**
 * @minItems 1
 */
export type ColumnIds = [string, ...string[]];
export type TableId1 = string;
export type SecretRef = string;
export type WorkspaceId5 = string;
export type ContentHash8 = string;
export type ResourceId1 = string;
export type RecordId4 = string;
export type RecordType4 = "connection_record";
export type WorkspaceId6 = string;
export type ContentHash9 = string;
export type AuthorizationFingerprint = string;
export type DataRevision = string;
export type EndedAt = string | null;
export type Code =
  | "invalid_contract"
  | "unsupported_schema_version"
  | "unsupported_operator"
  | "unsupported_query_shape"
  | "unsupported_display"
  | "clarification_required"
  | "access_denied"
  | "stale_source"
  | "stale_catalog"
  | "stale_authorization"
  | "illegal_aggregation"
  | "unsafe_sql"
  | "invalid_bindings"
  | "model_unavailable"
  | "invalid_model_output"
  | "model_timeout"
  | "query_timeout"
  | "resource_limit"
  | "source_unavailable"
  | "version_conflict"
  | "run_binding_conflict"
  | "idempotency_conflict"
  | "storage_unavailable"
  | "interrupted"
  | "import_rejected"
  | "unsupported_profile"
  | "unsupported_policy"
  | "missing_prerequisite"
  | "disk_pressure"
  | "unsafe_data_dir"
  | "port_in_use"
  | "init_failed"
  | "not_ready"
  | "config_drift"
  | "config_conflict"
  | "schema_drift";
export type MessageKey = string;
export type Retryable = boolean;
export type JobId = string;
export type ObjectId1 = string;
export type RequestId = string;
export type Stage = string;
export type WorkspaceId7 = string;
export type ExecutionId = string;
export type JobId1 = string;
export type MaterializedRows = number;
export type ObservedBytes = number;
export type ObservedRows = number;
export type CatalogReleaseId = string;
export type CompilerVersion = string;
export type ContractSchemaVersion = "1.0.0";
export type PolicyVersion = number;
export type RendererVersion = string;
export type SourceSnapshotId1 = string;
export type PlanId = string;
export type QueryId = string;
export type ResultId = string | null;
export type StartedAt = string;
export type State1 = "running" | "completed" | "failed" | "cancelled";
export type RecordId5 = string;
export type RecordType5 = "execution_record";
export type WorkspaceId8 = string;
export type ContentHash10 = string;
export type AttemptId = string;
export type EndedAt1 = string | null;
export type InputTokens = number | null;
export type JobId2 = string;
export type Ordinal = number;
export type Outcome = "reserved" | "succeeded" | "failed" | "timeout" | "cancelled";
export type OutputTokens = number | null;
export type ProviderId = string;
export type Purpose = "initial" | "repair";
export type RequestHash = string;
export type StartedAt1 = string;
export type UsageStatus = "known" | "unknown" | "not_called";
export type RecordId6 = string;
export type RecordType6 = "model_attempt";
export type WorkspaceId9 = string;
export type ContentHash11 = string;
export type ActorId = string;
export type AuthVersion = number;
export type AuthorizationFingerprint1 = string;
export type BaseBindingRevision = number;
export type BindingId = string;
export type CreatedAt = string;
export type DashboardId = string;
export type DataRevision1 = string;
export type DocumentQueryId = string;
export type EvidenceId1 = string;
export type ExecutionId1 = string;
export type FactSetId = string;
export type PlanId1 = string;
export type QueryId1 = string;
export type RecipeId = string;
export type ResultId1 = string;
export type WidgetId = string;
export type Entries = RunBindingEntry[];
export type JobId3 = string;
export type Mode = "create" | "same_snapshot" | "new_source" | "presentation_copy";
export type Revision = number;
export type RunId = string;
export type VersionId = string;
export type WorkspaceId10 = string;
export type RecordId7 = string;
export type RecordType7 = "run_binding";
export type WorkspaceId11 = string;
export type ContentHash12 = string;
export type ContentHash13 = string;
export type MediaType = "text/plain" | "application/json" | "text/csv" | "application/octet-stream";
export type RecordId8 = string;
export type RecordType8 = "content_artifact";
export type WorkspaceId12 = string;
export type ContentHash14 = string;
export type ContractIds2 = string[];
export type DocumentQueryId1 = string;
export type InitialPlanId = string;
/**
 * @maxItems 2
 */
export type DimensionIds = [] | [string] | [string, string];
export type Display = "number" | "table" | "bar" | "line";
export type DimensionId1 = string;
export type Op = "eq";
export type Value = StringParam | IntegerParam | DecimalParam | BooleanParam | DateParam;
export type Type = "string";
export type Value1 = string;
export type Type1 = "integer";
export type Value2 = number;
export type Type2 = "decimal";
export type Value3 = string;
export type Type3 = "boolean";
export type Value4 = boolean;
export type Type4 = "date";
export type Value5 = string;
export type DimensionId2 = string;
export type Op1 = "in";
/**
 * @minItems 1
 * @maxItems 100
 */
export type Values = [
  StringParam | IntegerParam | DecimalParam | BooleanParam | DateParam,
  ...(StringParam | IntegerParam | DecimalParam | BooleanParam | DateParam)[]
];
export type Filters = (EqPredicate | InPredicate)[];
export type Intent = "query";
/**
 * @minItems 1
 * @maxItems 4
 */
export type MetricIds = [string] | [string, string] | [string, string, string] | [string, string, string, string];
export type ObjectId2 = string;
export type Operator = "sum" | "count" | "period_end" | "ratio_of_sums" | "weighted_mean" | "distinct_count";
export type SchemaVersion1 = "openbi/request_proposal/v1";
export type End = string;
export type FieldDimensionId = string;
export type Start = string;
export type Timezone =
  | "Africa/Abidjan"
  | "Africa/Accra"
  | "Africa/Addis_Ababa"
  | "Africa/Algiers"
  | "Africa/Asmara"
  | "Africa/Asmera"
  | "Africa/Bamako"
  | "Africa/Bangui"
  | "Africa/Banjul"
  | "Africa/Bissau"
  | "Africa/Blantyre"
  | "Africa/Brazzaville"
  | "Africa/Bujumbura"
  | "Africa/Cairo"
  | "Africa/Casablanca"
  | "Africa/Ceuta"
  | "Africa/Conakry"
  | "Africa/Dakar"
  | "Africa/Dar_es_Salaam"
  | "Africa/Djibouti"
  | "Africa/Douala"
  | "Africa/El_Aaiun"
  | "Africa/Freetown"
  | "Africa/Gaborone"
  | "Africa/Harare"
  | "Africa/Johannesburg"
  | "Africa/Juba"
  | "Africa/Kampala"
  | "Africa/Khartoum"
  | "Africa/Kigali"
  | "Africa/Kinshasa"
  | "Africa/Lagos"
  | "Africa/Libreville"
  | "Africa/Lome"
  | "Africa/Luanda"
  | "Africa/Lubumbashi"
  | "Africa/Lusaka"
  | "Africa/Malabo"
  | "Africa/Maputo"
  | "Africa/Maseru"
  | "Africa/Mbabane"
  | "Africa/Mogadishu"
  | "Africa/Monrovia"
  | "Africa/Nairobi"
  | "Africa/Ndjamena"
  | "Africa/Niamey"
  | "Africa/Nouakchott"
  | "Africa/Ouagadougou"
  | "Africa/Porto-Novo"
  | "Africa/Sao_Tome"
  | "Africa/Timbuktu"
  | "Africa/Tripoli"
  | "Africa/Tunis"
  | "Africa/Windhoek"
  | "America/Adak"
  | "America/Anchorage"
  | "America/Anguilla"
  | "America/Antigua"
  | "America/Araguaina"
  | "America/Argentina/Buenos_Aires"
  | "America/Argentina/Catamarca"
  | "America/Argentina/ComodRivadavia"
  | "America/Argentina/Cordoba"
  | "America/Argentina/Jujuy"
  | "America/Argentina/La_Rioja"
  | "America/Argentina/Mendoza"
  | "America/Argentina/Rio_Gallegos"
  | "America/Argentina/Salta"
  | "America/Argentina/San_Juan"
  | "America/Argentina/San_Luis"
  | "America/Argentina/Tucuman"
  | "America/Argentina/Ushuaia"
  | "America/Aruba"
  | "America/Asuncion"
  | "America/Atikokan"
  | "America/Atka"
  | "America/Bahia"
  | "America/Bahia_Banderas"
  | "America/Barbados"
  | "America/Belem"
  | "America/Belize"
  | "America/Blanc-Sablon"
  | "America/Boa_Vista"
  | "America/Bogota"
  | "America/Boise"
  | "America/Buenos_Aires"
  | "America/Cambridge_Bay"
  | "America/Campo_Grande"
  | "America/Cancun"
  | "America/Caracas"
  | "America/Catamarca"
  | "America/Cayenne"
  | "America/Cayman"
  | "America/Chicago"
  | "America/Chihuahua"
  | "America/Ciudad_Juarez"
  | "America/Coral_Harbour"
  | "America/Cordoba"
  | "America/Costa_Rica"
  | "America/Coyhaique"
  | "America/Creston"
  | "America/Cuiaba"
  | "America/Curacao"
  | "America/Danmarkshavn"
  | "America/Dawson"
  | "America/Dawson_Creek"
  | "America/Denver"
  | "America/Detroit"
  | "America/Dominica"
  | "America/Edmonton"
  | "America/Eirunepe"
  | "America/El_Salvador"
  | "America/Ensenada"
  | "America/Fort_Nelson"
  | "America/Fort_Wayne"
  | "America/Fortaleza"
  | "America/Glace_Bay"
  | "America/Godthab"
  | "America/Goose_Bay"
  | "America/Grand_Turk"
  | "America/Grenada"
  | "America/Guadeloupe"
  | "America/Guatemala"
  | "America/Guayaquil"
  | "America/Guyana"
  | "America/Halifax"
  | "America/Havana"
  | "America/Hermosillo"
  | "America/Indiana/Indianapolis"
  | "America/Indiana/Knox"
  | "America/Indiana/Marengo"
  | "America/Indiana/Petersburg"
  | "America/Indiana/Tell_City"
  | "America/Indiana/Vevay"
  | "America/Indiana/Vincennes"
  | "America/Indiana/Winamac"
  | "America/Indianapolis"
  | "America/Inuvik"
  | "America/Iqaluit"
  | "America/Jamaica"
  | "America/Jujuy"
  | "America/Juneau"
  | "America/Kentucky/Louisville"
  | "America/Kentucky/Monticello"
  | "America/Knox_IN"
  | "America/Kralendijk"
  | "America/La_Paz"
  | "America/Lima"
  | "America/Los_Angeles"
  | "America/Louisville"
  | "America/Lower_Princes"
  | "America/Maceio"
  | "America/Managua"
  | "America/Manaus"
  | "America/Marigot"
  | "America/Martinique"
  | "America/Matamoros"
  | "America/Mazatlan"
  | "America/Mendoza"
  | "America/Menominee"
  | "America/Merida"
  | "America/Metlakatla"
  | "America/Mexico_City"
  | "America/Miquelon"
  | "America/Moncton"
  | "America/Monterrey"
  | "America/Montevideo"
  | "America/Montreal"
  | "America/Montserrat"
  | "America/Nassau"
  | "America/New_York"
  | "America/Nipigon"
  | "America/Nome"
  | "America/Noronha"
  | "America/North_Dakota/Beulah"
  | "America/North_Dakota/Center"
  | "America/North_Dakota/New_Salem"
  | "America/Nuuk"
  | "America/Ojinaga"
  | "America/Panama"
  | "America/Pangnirtung"
  | "America/Paramaribo"
  | "America/Phoenix"
  | "America/Port-au-Prince"
  | "America/Port_of_Spain"
  | "America/Porto_Acre"
  | "America/Porto_Velho"
  | "America/Puerto_Rico"
  | "America/Punta_Arenas"
  | "America/Rainy_River"
  | "America/Rankin_Inlet"
  | "America/Recife"
  | "America/Regina"
  | "America/Resolute"
  | "America/Rio_Branco"
  | "America/Rosario"
  | "America/Santa_Isabel"
  | "America/Santarem"
  | "America/Santiago"
  | "America/Santo_Domingo"
  | "America/Sao_Paulo"
  | "America/Scoresbysund"
  | "America/Shiprock"
  | "America/Sitka"
  | "America/St_Barthelemy"
  | "America/St_Johns"
  | "America/St_Kitts"
  | "America/St_Lucia"
  | "America/St_Thomas"
  | "America/St_Vincent"
  | "America/Swift_Current"
  | "America/Tegucigalpa"
  | "America/Thule"
  | "America/Thunder_Bay"
  | "America/Tijuana"
  | "America/Toronto"
  | "America/Tortola"
  | "America/Vancouver"
  | "America/Virgin"
  | "America/Whitehorse"
  | "America/Winnipeg"
  | "America/Yakutat"
  | "America/Yellowknife"
  | "Antarctica/Casey"
  | "Antarctica/Davis"
  | "Antarctica/DumontDUrville"
  | "Antarctica/Macquarie"
  | "Antarctica/Mawson"
  | "Antarctica/McMurdo"
  | "Antarctica/Palmer"
  | "Antarctica/Rothera"
  | "Antarctica/South_Pole"
  | "Antarctica/Syowa"
  | "Antarctica/Troll"
  | "Antarctica/Vostok"
  | "Arctic/Longyearbyen"
  | "Asia/Aden"
  | "Asia/Almaty"
  | "Asia/Amman"
  | "Asia/Anadyr"
  | "Asia/Aqtau"
  | "Asia/Aqtobe"
  | "Asia/Ashgabat"
  | "Asia/Ashkhabad"
  | "Asia/Atyrau"
  | "Asia/Baghdad"
  | "Asia/Bahrain"
  | "Asia/Baku"
  | "Asia/Bangkok"
  | "Asia/Barnaul"
  | "Asia/Beirut"
  | "Asia/Bishkek"
  | "Asia/Brunei"
  | "Asia/Calcutta"
  | "Asia/Chita"
  | "Asia/Choibalsan"
  | "Asia/Chongqing"
  | "Asia/Chungking"
  | "Asia/Colombo"
  | "Asia/Dacca"
  | "Asia/Damascus"
  | "Asia/Dhaka"
  | "Asia/Dili"
  | "Asia/Dubai"
  | "Asia/Dushanbe"
  | "Asia/Famagusta"
  | "Asia/Gaza"
  | "Asia/Harbin"
  | "Asia/Hebron"
  | "Asia/Ho_Chi_Minh"
  | "Asia/Hong_Kong"
  | "Asia/Hovd"
  | "Asia/Irkutsk"
  | "Asia/Istanbul"
  | "Asia/Jakarta"
  | "Asia/Jayapura"
  | "Asia/Jerusalem"
  | "Asia/Kabul"
  | "Asia/Kamchatka"
  | "Asia/Karachi"
  | "Asia/Kashgar"
  | "Asia/Kathmandu"
  | "Asia/Katmandu"
  | "Asia/Khandyga"
  | "Asia/Kolkata"
  | "Asia/Krasnoyarsk"
  | "Asia/Kuala_Lumpur"
  | "Asia/Kuching"
  | "Asia/Kuwait"
  | "Asia/Macao"
  | "Asia/Macau"
  | "Asia/Magadan"
  | "Asia/Makassar"
  | "Asia/Manila"
  | "Asia/Muscat"
  | "Asia/Nicosia"
  | "Asia/Novokuznetsk"
  | "Asia/Novosibirsk"
  | "Asia/Omsk"
  | "Asia/Oral"
  | "Asia/Phnom_Penh"
  | "Asia/Pontianak"
  | "Asia/Pyongyang"
  | "Asia/Qatar"
  | "Asia/Qostanay"
  | "Asia/Qyzylorda"
  | "Asia/Rangoon"
  | "Asia/Riyadh"
  | "Asia/Saigon"
  | "Asia/Sakhalin"
  | "Asia/Samarkand"
  | "Asia/Seoul"
  | "Asia/Shanghai"
  | "Asia/Singapore"
  | "Asia/Srednekolymsk"
  | "Asia/Taipei"
  | "Asia/Tashkent"
  | "Asia/Tbilisi"
  | "Asia/Tehran"
  | "Asia/Tel_Aviv"
  | "Asia/Thimbu"
  | "Asia/Thimphu"
  | "Asia/Tokyo"
  | "Asia/Tomsk"
  | "Asia/Ujung_Pandang"
  | "Asia/Ulaanbaatar"
  | "Asia/Ulan_Bator"
  | "Asia/Urumqi"
  | "Asia/Ust-Nera"
  | "Asia/Vientiane"
  | "Asia/Vladivostok"
  | "Asia/Yakutsk"
  | "Asia/Yangon"
  | "Asia/Yekaterinburg"
  | "Asia/Yerevan"
  | "Atlantic/Azores"
  | "Atlantic/Bermuda"
  | "Atlantic/Canary"
  | "Atlantic/Cape_Verde"
  | "Atlantic/Faeroe"
  | "Atlantic/Faroe"
  | "Atlantic/Jan_Mayen"
  | "Atlantic/Madeira"
  | "Atlantic/Reykjavik"
  | "Atlantic/South_Georgia"
  | "Atlantic/St_Helena"
  | "Atlantic/Stanley"
  | "Australia/ACT"
  | "Australia/Adelaide"
  | "Australia/Brisbane"
  | "Australia/Broken_Hill"
  | "Australia/Canberra"
  | "Australia/Currie"
  | "Australia/Darwin"
  | "Australia/Eucla"
  | "Australia/Hobart"
  | "Australia/LHI"
  | "Australia/Lindeman"
  | "Australia/Lord_Howe"
  | "Australia/Melbourne"
  | "Australia/NSW"
  | "Australia/North"
  | "Australia/Perth"
  | "Australia/Queensland"
  | "Australia/South"
  | "Australia/Sydney"
  | "Australia/Tasmania"
  | "Australia/Victoria"
  | "Australia/West"
  | "Australia/Yancowinna"
  | "Brazil/Acre"
  | "Brazil/DeNoronha"
  | "Brazil/East"
  | "Brazil/West"
  | "CET"
  | "CST6CDT"
  | "Canada/Atlantic"
  | "Canada/Central"
  | "Canada/Eastern"
  | "Canada/Mountain"
  | "Canada/Newfoundland"
  | "Canada/Pacific"
  | "Canada/Saskatchewan"
  | "Canada/Yukon"
  | "Chile/Continental"
  | "Chile/EasterIsland"
  | "Cuba"
  | "EET"
  | "EST"
  | "EST5EDT"
  | "Egypt"
  | "Eire"
  | "Etc/GMT"
  | "Etc/GMT+0"
  | "Etc/GMT+1"
  | "Etc/GMT+10"
  | "Etc/GMT+11"
  | "Etc/GMT+12"
  | "Etc/GMT+2"
  | "Etc/GMT+3"
  | "Etc/GMT+4"
  | "Etc/GMT+5"
  | "Etc/GMT+6"
  | "Etc/GMT+7"
  | "Etc/GMT+8"
  | "Etc/GMT+9"
  | "Etc/GMT-0"
  | "Etc/GMT-1"
  | "Etc/GMT-10"
  | "Etc/GMT-11"
  | "Etc/GMT-12"
  | "Etc/GMT-13"
  | "Etc/GMT-14"
  | "Etc/GMT-2"
  | "Etc/GMT-3"
  | "Etc/GMT-4"
  | "Etc/GMT-5"
  | "Etc/GMT-6"
  | "Etc/GMT-7"
  | "Etc/GMT-8"
  | "Etc/GMT-9"
  | "Etc/GMT0"
  | "Etc/Greenwich"
  | "Etc/UCT"
  | "Etc/UTC"
  | "Etc/Universal"
  | "Etc/Zulu"
  | "Europe/Amsterdam"
  | "Europe/Andorra"
  | "Europe/Astrakhan"
  | "Europe/Athens"
  | "Europe/Belfast"
  | "Europe/Belgrade"
  | "Europe/Berlin"
  | "Europe/Bratislava"
  | "Europe/Brussels"
  | "Europe/Bucharest"
  | "Europe/Budapest"
  | "Europe/Busingen"
  | "Europe/Chisinau"
  | "Europe/Copenhagen"
  | "Europe/Dublin"
  | "Europe/Gibraltar"
  | "Europe/Guernsey"
  | "Europe/Helsinki"
  | "Europe/Isle_of_Man"
  | "Europe/Istanbul"
  | "Europe/Jersey"
  | "Europe/Kaliningrad"
  | "Europe/Kiev"
  | "Europe/Kirov"
  | "Europe/Kyiv"
  | "Europe/Lisbon"
  | "Europe/Ljubljana"
  | "Europe/London"
  | "Europe/Luxembourg"
  | "Europe/Madrid"
  | "Europe/Malta"
  | "Europe/Mariehamn"
  | "Europe/Minsk"
  | "Europe/Monaco"
  | "Europe/Moscow"
  | "Europe/Nicosia"
  | "Europe/Oslo"
  | "Europe/Paris"
  | "Europe/Podgorica"
  | "Europe/Prague"
  | "Europe/Riga"
  | "Europe/Rome"
  | "Europe/Samara"
  | "Europe/San_Marino"
  | "Europe/Sarajevo"
  | "Europe/Saratov"
  | "Europe/Simferopol"
  | "Europe/Skopje"
  | "Europe/Sofia"
  | "Europe/Stockholm"
  | "Europe/Tallinn"
  | "Europe/Tirane"
  | "Europe/Tiraspol"
  | "Europe/Ulyanovsk"
  | "Europe/Uzhgorod"
  | "Europe/Vaduz"
  | "Europe/Vatican"
  | "Europe/Vienna"
  | "Europe/Vilnius"
  | "Europe/Volgograd"
  | "Europe/Warsaw"
  | "Europe/Zagreb"
  | "Europe/Zaporozhye"
  | "Europe/Zurich"
  | "Factory"
  | "GB"
  | "GB-Eire"
  | "GMT"
  | "GMT+0"
  | "GMT-0"
  | "GMT0"
  | "Greenwich"
  | "HST"
  | "Hongkong"
  | "Iceland"
  | "Indian/Antananarivo"
  | "Indian/Chagos"
  | "Indian/Christmas"
  | "Indian/Cocos"
  | "Indian/Comoro"
  | "Indian/Kerguelen"
  | "Indian/Mahe"
  | "Indian/Maldives"
  | "Indian/Mauritius"
  | "Indian/Mayotte"
  | "Indian/Reunion"
  | "Iran"
  | "Israel"
  | "Jamaica"
  | "Japan"
  | "Kwajalein"
  | "Libya"
  | "MET"
  | "MST"
  | "MST7MDT"
  | "Mexico/BajaNorte"
  | "Mexico/BajaSur"
  | "Mexico/General"
  | "NZ"
  | "NZ-CHAT"
  | "Navajo"
  | "PRC"
  | "PST8PDT"
  | "Pacific/Apia"
  | "Pacific/Auckland"
  | "Pacific/Bougainville"
  | "Pacific/Chatham"
  | "Pacific/Chuuk"
  | "Pacific/Easter"
  | "Pacific/Efate"
  | "Pacific/Enderbury"
  | "Pacific/Fakaofo"
  | "Pacific/Fiji"
  | "Pacific/Funafuti"
  | "Pacific/Galapagos"
  | "Pacific/Gambier"
  | "Pacific/Guadalcanal"
  | "Pacific/Guam"
  | "Pacific/Honolulu"
  | "Pacific/Johnston"
  | "Pacific/Kanton"
  | "Pacific/Kiritimati"
  | "Pacific/Kosrae"
  | "Pacific/Kwajalein"
  | "Pacific/Majuro"
  | "Pacific/Marquesas"
  | "Pacific/Midway"
  | "Pacific/Nauru"
  | "Pacific/Niue"
  | "Pacific/Norfolk"
  | "Pacific/Noumea"
  | "Pacific/Pago_Pago"
  | "Pacific/Palau"
  | "Pacific/Pitcairn"
  | "Pacific/Pohnpei"
  | "Pacific/Ponape"
  | "Pacific/Port_Moresby"
  | "Pacific/Rarotonga"
  | "Pacific/Saipan"
  | "Pacific/Samoa"
  | "Pacific/Tahiti"
  | "Pacific/Tarawa"
  | "Pacific/Tongatapu"
  | "Pacific/Truk"
  | "Pacific/Wake"
  | "Pacific/Wallis"
  | "Pacific/Yap"
  | "Poland"
  | "Portugal"
  | "ROC"
  | "ROK"
  | "Singapore"
  | "Turkey"
  | "UCT"
  | "US/Alaska"
  | "US/Aleutian"
  | "US/Arizona"
  | "US/Central"
  | "US/East-Indiana"
  | "US/Eastern"
  | "US/Hawaii"
  | "US/Indiana-Starke"
  | "US/Michigan"
  | "US/Mountain"
  | "US/Pacific"
  | "US/Samoa"
  | "UTC"
  | "Universal"
  | "W-SU"
  | "WET"
  | "Zulu";
export type Title = string;
export type WorkspaceId13 = string;
export type RecipeId1 = string;
export type SemanticSignature = string;
export type RecordId9 = string;
export type RecordType9 = "query_recipe";
export type WorkspaceId14 = string;
export type ContentHash15 = string;
export type AuthorizationFingerprint2 = string | null;
export type OwnerActorId = string;
export type Readers = string[];
export type RequiredColumnIds = string[];
export type RequiredMetricIds = string[];
export type WorkspaceId15 = string;
export type RecordId10 = string;
export type RecordType10 = "artifact_acl";
export type WorkspaceId16 = string;

export interface ResourceArtifact {
  content_hash: ContentHash;
  payload: ResourceRecord;
  record_id: RecordId;
  record_type: RecordType;
  workspace_id: WorkspaceId1;
}
export interface ResourceRecord {
  canonical_path: CanonicalPath;
  content_hash: ContentHash1;
  device_id: DeviceId;
  file_id: FileId;
  kind: Kind;
  read_only: ReadOnly;
  registered_at: RegisteredAt;
  registered_by: RegisteredBy;
  resource_id: ResourceId;
  workspace_id: WorkspaceId;
}
export interface DraftArtifact {
  content_hash: ContentHash2;
  payload: CatalogDraft;
  record_id: RecordId1;
  record_type: RecordType1;
  workspace_id: WorkspaceId2;
}
export interface CatalogDraft {
  content_hash: ContentHash3;
  contract_ids: ContractIds;
  dimensions: Dimensions;
  draft_id: DraftId;
  source_snapshot_id: SourceSnapshotId;
  state: State;
}
export interface CatalogDimension {
  dimension_id: DimensionId;
  entity_domain: EntityDomain;
  field: FieldRef;
  label: Label;
}
export interface FieldRef {
  column_id: ColumnId;
  table_id: TableId;
}
export interface ConfirmationArtifact {
  content_hash: ContentHash4;
  payload: ConfirmationRecord;
  record_id: RecordId2;
  record_type: RecordType2;
  workspace_id: WorkspaceId3;
}
export interface ConfirmationRecord {
  approval: CatalogApproval;
  approved_at: ApprovedAt;
  approved_by: ApprovedBy;
}
export interface CatalogApproval {
  contract_ids: ContractIds1;
  decision: Decision;
  draft_hash: DraftHash;
  draft_id: DraftId1;
  evidence_ids: EvidenceIds;
  note: Note;
}
export interface EvidenceArtifact {
  content_hash: ContentHash5;
  payload: EvidenceRecord;
  record_id: RecordId3;
  record_type: RecordType3;
  workspace_id: WorkspaceId4;
}
export interface EvidenceRecord {
  content_artifact_id: ContentArtifactId;
  content_hash: ContentHash6;
  evidence_id: EvidenceId;
  kind: Kind1;
  observed_at: ObservedAt;
  scope: Scope;
  visibility: Visibility;
}
export interface ConnectionArtifact {
  content_hash: ContentHash7;
  payload: ConnectionRecord;
  record_id: RecordId4;
  record_type: RecordType4;
  workspace_id: WorkspaceId6;
}
export interface ConnectionRecord {
  connection: ConnectionSpec;
  content_hash: ContentHash8;
  resource_id: ResourceId1;
}
export interface ConnectionSpec {
  egress: Egress;
  kind: Kind2;
  location_ref: LocationRef;
  object_id: ObjectId;
  provenance: Provenance;
  read_only: ReadOnly1;
  sample_limit: SampleLimit;
  schema_version: SchemaVersion;
  scope: Scope1;
  secret_ref?: SecretRef;
  workspace_id: WorkspaceId5;
}
export interface Provenance {
  origin: Origin;
  parents: Parents;
  producer: Producer;
}
export interface ScopeEntry {
  column_ids: ColumnIds;
  table_id: TableId1;
}
export interface ExecutionArtifact {
  content_hash: ContentHash9;
  payload: ExecutionRecord;
  record_id: RecordId5;
  record_type: RecordType5;
  workspace_id: WorkspaceId8;
}
export interface ExecutionRecord {
  authorization_fingerprint: AuthorizationFingerprint;
  data_revision: DataRevision;
  ended_at: EndedAt;
  error: ErrorInfo | null;
  execution_id: ExecutionId;
  job_id: JobId1;
  materialized_rows: MaterializedRows;
  observed_bytes: ObservedBytes;
  observed_rows: ObservedRows;
  pins: VersionPins;
  plan_id: PlanId;
  query_id: QueryId;
  result_id: ResultId;
  started_at: StartedAt;
  state: State1;
}
export interface ErrorInfo {
  code: Code;
  message_key: MessageKey;
  retryable: Retryable;
  safe_context: SafeContext;
}
export interface SafeContext {
  job_id?: JobId;
  object_id?: ObjectId1;
  request_id?: RequestId;
  stage?: Stage;
  workspace_id?: WorkspaceId7;
}
export interface VersionPins {
  catalog_release_id: CatalogReleaseId;
  compiler_version: CompilerVersion;
  contract_schema_version: ContractSchemaVersion;
  policy_version: PolicyVersion;
  renderer_version: RendererVersion;
  source_snapshot_id: SourceSnapshotId1;
}
export interface AttemptArtifact {
  content_hash: ContentHash10;
  payload: ModelAttempt;
  record_id: RecordId6;
  record_type: RecordType6;
  workspace_id: WorkspaceId9;
}
export interface ModelAttempt {
  attempt_id: AttemptId;
  ended_at: EndedAt1;
  error: ErrorInfo | null;
  input_tokens: InputTokens;
  job_id: JobId2;
  ordinal: Ordinal;
  outcome: Outcome;
  output_tokens: OutputTokens;
  provider_id: ProviderId;
  purpose: Purpose;
  request_hash: RequestHash;
  started_at: StartedAt1;
  usage_status: UsageStatus;
}
export interface BindingArtifact {
  content_hash: ContentHash11;
  payload: RunBinding;
  record_id: RecordId7;
  record_type: RecordType7;
  workspace_id: WorkspaceId11;
}
export interface RunBinding {
  actor_id: ActorId;
  auth_version: AuthVersion;
  authorization_fingerprint: AuthorizationFingerprint1;
  base_binding_revision: BaseBindingRevision;
  binding_id: BindingId;
  created_at: CreatedAt;
  dashboard_id: DashboardId;
  entries: Entries;
  job_id: JobId3;
  mode: Mode;
  revision: Revision;
  run_id: RunId;
  version_id: VersionId;
  workspace_id: WorkspaceId10;
}
export interface RunBindingEntry {
  data_revision: DataRevision1;
  document_query_id: DocumentQueryId;
  evidence_id: EvidenceId1;
  execution_id: ExecutionId1;
  fact_set_id: FactSetId;
  pins: VersionPins;
  plan_id: PlanId1;
  query_id: QueryId1;
  recipe_id: RecipeId;
  result_id: ResultId1;
  widget_id: WidgetId;
}
export interface ContentArtifactRecord {
  content_hash: ContentHash12;
  payload: ContentArtifact;
  record_id: RecordId8;
  record_type: RecordType8;
  workspace_id: WorkspaceId12;
}
/**
 * Metadata for the existing raw content artifact reference; bytes stored separately.
 */
export interface ContentArtifact {
  content_hash: ContentHash13;
  media_type: MediaType;
}
export interface RecipeArtifact {
  content_hash: ContentHash14;
  payload: QueryRecipe;
  record_id: RecordId9;
  record_type: RecordType9;
  workspace_id: WorkspaceId14;
}
export interface QueryRecipe {
  contract_ids: ContractIds2;
  document_query_id: DocumentQueryId1;
  initial_pins: VersionPins;
  initial_plan_id: InitialPlanId;
  proposal: RequestProposal;
  recipe_id: RecipeId1;
  semantic_signature: SemanticSignature;
}
export interface RequestProposal {
  dimension_ids: DimensionIds;
  display: Display;
  filters: Filters;
  intent: Intent;
  metric_ids: MetricIds;
  object_id: ObjectId2;
  operator: Operator;
  provenance: Provenance;
  schema_version: SchemaVersion1;
  time: TimeWindow | null;
  title?: Title;
  workspace_id: WorkspaceId13;
}
export interface EqPredicate {
  dimension_id: DimensionId1;
  op: Op;
  value: Value;
}
export interface StringParam {
  type: Type;
  value: Value1;
}
export interface IntegerParam {
  type: Type1;
  value: Value2;
}
export interface DecimalParam {
  type: Type2;
  value: Value3;
}
export interface BooleanParam {
  type: Type3;
  value: Value4;
}
export interface DateParam {
  type: Type4;
  value: Value5;
}
export interface InPredicate {
  dimension_id: DimensionId2;
  op: Op1;
  values: Values;
}
export interface TimeWindow {
  end: End;
  field_dimension_id: FieldDimensionId;
  start: Start;
  timezone: Timezone;
}
export interface ACLArtifact {
  content_hash: ContentHash15;
  payload: ArtifactACL;
  record_id: RecordId10;
  record_type: RecordType10;
  workspace_id: WorkspaceId16;
}
export interface ArtifactACL {
  authorization_fingerprint: AuthorizationFingerprint2;
  owner_actor_id: OwnerActorId;
  readers: Readers;
  required_column_ids: RequiredColumnIds;
  required_metric_ids: RequiredMetricIds;
  workspace_id: WorkspaceId15;
}
