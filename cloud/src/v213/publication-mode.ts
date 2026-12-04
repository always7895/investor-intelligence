import contract from "../../../config/v213-r75-publication-mode-v2.json";
import { canonicalJson, sha256Hex } from "./shared-kit";
export const R75_PUBLICATION_MODE_CONTRACT_ID = contract.contract_id, r75PublicationModeContractHash = () => sha256Hex(canonicalJson(contract));
