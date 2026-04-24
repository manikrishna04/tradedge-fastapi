from __future__ import annotations

from typing import Literal

from pydantic import AnyHttpUrl, BaseModel, ConfigDict, Field, field_validator

AMOUNT_PATTERN = r"^\d+(\.\d{1,2})?$"
DATE_PATTERN = r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$"


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class CountryCodeModel(StrictModel):
    @field_validator("*", mode="before")
    @classmethod
    def _strip_strings(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value


class ExporterAccountPayload(StrictModel):
    countryCode: str = Field(min_length=2, max_length=2)
    dba: str | None = Field(default=None, max_length=120)
    email: str
    legalName: str = Field(min_length=2)
    businessType: Literal["individual", "partnership", "pvt_ltd", "llp", "sole_proprietorship"] | None = None
    nickname: str | None = Field(default=None, min_length=2, max_length=40)

    @field_validator("countryCode")
    @classmethod
    def upper_country_code(cls, value: str) -> str:
        return value.upper()


class OnboardingAddressPayload(StrictModel):
    city: str = Field(min_length=2)
    country: str = Field(min_length=2, max_length=2)
    line1: str = Field(min_length=4)
    postalCode: str = Field(min_length=4)
    state: str = Field(min_length=2)

    @field_validator("country")
    @classmethod
    def upper_country_code(cls, value: str) -> str:
        return value.upper()


class OnboardingBusinessPayload(StrictModel):
    countryCode: str = Field(min_length=2, max_length=2)
    dateOfIncorporation: str
    dba: str = Field(min_length=3)
    email: str
    estimatedMonthlyVolume: str | None = None
    legalName: str = Field(min_length=2)
    businessType: Literal["individual", "partnership", "pvt_ltd", "llp", "sole_proprietorship"] | None = None
    merchantCategoryCode: str | None = None
    merchantSize: Literal["small", "medium", "large", "enterprise"] | None = None
    productCategory: Literal["goods", "services", "software"]
    productDescription: str = Field(min_length=10)
    website: AnyHttpUrl

    @field_validator("countryCode")
    @classmethod
    def upper_country_code(cls, value: str) -> str:
        return value.upper()


class OnboardingTaxPayload(StrictModel):
    businessId: str = Field(min_length=3)
    gst: str = Field(min_length=5)
    pan: str = Field(min_length=5)


class PayoutBankPayload(StrictModel):
    accountHolderName: str = Field(min_length=2)
    accountNumber: str = Field(min_length=6)
    city: str = Field(min_length=2)
    ifsc: str = Field(min_length=5)
    line1: str = Field(min_length=4)
    postalCode: str = Field(min_length=4)
    state: str = Field(min_length=2)


class CreatePayoutAddressPayload(StrictModel):
    bank: PayoutBankPayload


class PartnerAddressPayload(StrictModel):
    city: str = Field(min_length=2)
    country: str = Field(min_length=2, max_length=2)
    line1: str = Field(min_length=4)
    line2: str | None = Field(default=None, max_length=120)
    postalCode: str = Field(min_length=3)
    state: str = Field(min_length=2)

    @field_validator("country")
    @classmethod
    def upper_country_code(cls, value: str) -> str:
        return value.upper()


class CreatePartnerPayload(StrictModel):
    buyerCountry: str = Field(min_length=2, max_length=2)
    buyerName: str = Field(min_length=2)
    exporterAccountId: str = Field(min_length=1)
    referenceId: str = Field(min_length=1)

    @field_validator("buyerCountry")
    @classmethod
    def upper_country_code(cls, value: str) -> str:
        return value.upper()


class CreatePartnerAccountPayload(StrictModel):
    address: PartnerAddressPayload
    country: str = Field(min_length=2, max_length=2)
    email: str
    exporterAccountId: str = Field(min_length=1)
    legalName: str = Field(min_length=2)
    metadata: dict[str, str] | None = None
    nickname: str = Field(min_length=2)
    partnerType: Literal["company", "individual"]

    @field_validator("country")
    @classmethod
    def upper_country_code(cls, value: str) -> str:
        return value.upper()


class CreateReceivablePayload(StrictModel):
    amountUsd: float = Field(gt=0)
    description: str | None = Field(default=None, max_length=255)
    dueDate: str | None = Field(default=None, pattern=DATE_PATTERN)
    exporterAccountId: str = Field(min_length=1)
    invoiceId: str = Field(min_length=1)
    invoiceDocumentId: str | None = Field(default=None, min_length=1)
    invoiceNumber: str = Field(min_length=1)
    invoiceDate: str = Field(pattern=DATE_PATTERN)
    metadata: dict[str, str] | None = None
    partnerId: str = Field(min_length=1)
    referenceId: str = Field(min_length=1)
    transactionType: Literal["goods", "services", "software"]
    purposeCode: str = Field(min_length=1)


class ReceivableQuotePayload(StrictModel):
    amount: str = Field(pattern=AMOUNT_PATTERN)
    buyCurrency: str = Field(min_length=3, max_length=3)
    exporterAccountId: str = Field(min_length=1)
    sellCurrency: str = Field(min_length=3, max_length=3)
    type: Literal["payout_fx", "transfer_fx"] = "payout_fx"

    @field_validator("buyCurrency", "sellCurrency")
    @classmethod
    def upper_currency_code(cls, value: str) -> str:
        return value.upper()


class ReceivableQuoteLockPayload(StrictModel):
    amount: str = Field(pattern=AMOUNT_PATTERN)
    buyCurrency: str = Field(min_length=3, max_length=3)
    exporterAccountId: str = Field(min_length=1)
    lockDuration: Literal["120"] = "120"
    sellCurrency: str = Field(min_length=3, max_length=3)
    type: Literal["payout_fx"] = "payout_fx"

    @field_validator("buyCurrency", "sellCurrency")
    @classmethod
    def upper_currency_code(cls, value: str) -> str:
        return value.upper()


class PreviewReceivableReconciliationPayload(StrictModel):
    addressId: str | None = Field(default=None, min_length=1)
    amount: str = Field(pattern=AMOUNT_PATTERN)
    exporterAccountId: str = Field(min_length=1)
    liveFx: Literal["enabled", "disabled"] | None = None
    receivableId: str = Field(min_length=1)
    reconciliationTime: int | None = Field(default=None, gt=0)


class ReconcileReceivablePayload(StrictModel):
    addressId: str | None = Field(default=None, min_length=1)
    amount: str = Field(pattern=AMOUNT_PATTERN)
    debitAccountId: str | None = Field(default=None, min_length=1)
    exporterAccountId: str = Field(min_length=1)
    liveFx: Literal["enabled", "disabled"] | None = None
    quoteLockId: str | None = Field(default=None, min_length=1)
    receivableId: str = Field(min_length=1)


class SimulatePaymentPayload(StrictModel):
    exporterAccountId: str = Field(min_length=1)
    receivableId: str = Field(min_length=1)


class CreatePayoutPayload(StrictModel):
    amountInr: float = Field(gt=0)
    exporterAccountId: str = Field(min_length=1)
    referenceId: str = Field(min_length=1)


class StatusRequestPayload(StrictModel):
    exporterAccountId: str = Field(min_length=1)
    payoutId: str | None = None
    receivableId: str | None = None


class TopupPayload(StrictModel):
    amount: str = Field(pattern=AMOUNT_PATTERN)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    description: str | None = Field(default=None, max_length=255)
    metadata: dict[str, str] | None = None

    @field_validator("currency")
    @classmethod
    def upper_currency_code(cls, value: str) -> str:
        return value.upper()


class OnboardingBasicInfoPayload(StrictModel):
    email: str
    legalName: str = Field(min_length=2)
    dba: str = Field(min_length=3)
    businessType: Literal["individual", "partnership", "pvt_ltd", "llp", "sole_proprietorship"]


class OnboardingAboutBusinessPayload(StrictModel):
    dateOfIncorporation: str = Field(min_length=1)
    productCategory: Literal["goods", "services", "software"]
    productDescription: str = Field(min_length=10)
    registeredAddress: OnboardingAddressPayload
    website: AnyHttpUrl


class OnboardingBusinessIdentifiersPayload(StrictModel):
    businessId: str = Field(min_length=3)
    pan: str = Field(min_length=5)
    gst: str = Field(min_length=5)


class OnboardingPersonPayload(StrictModel):
    fullName: str = Field(min_length=2)
    pan: str = Field(min_length=5)


class OnboardingPersonalInfoPayload(StrictModel):
    primaryDirector: OnboardingPersonPayload
    secondaryDirector: OnboardingPersonPayload


class OnboardingBankDetailsPayload(StrictModel):
    accountHolderName: str = Field(min_length=2)
    accountNumber: str = Field(min_length=6)
    ifsc: str = Field(min_length=5)
    line1: str = Field(min_length=4)
    city: str = Field(min_length=2)
    state: str = Field(min_length=2)
    postalCode: str = Field(min_length=4)


class OnboardingFeesPayload(StrictModel):
    estimatedMonthlyVolume: str = Field(min_length=1)
    merchantCategoryCode: str = Field(min_length=3)
    merchantSize: Literal["small", "medium", "large", "enterprise"]
    purposeCodes: list[str] = Field(min_length=1)


class OnboardingSummaryPayload(StrictModel):
    termsAccepted: Literal[True]
    dataAccuracy: Literal[True]


class MultiStepOnboardingPayload(StrictModel):
    existingAccountId: str | None = None
    basicInfo: OnboardingBasicInfoPayload
    aboutBusiness: OnboardingAboutBusinessPayload
    businessIdentifiers: OnboardingBusinessIdentifiersPayload
    personalInfo: OnboardingPersonalInfoPayload
    bankDetails: OnboardingBankDetailsPayload
    fees: OnboardingFeesPayload
    summary: OnboardingSummaryPayload


class UpdateConnectedUserPayload(StrictModel):
    address: OnboardingAddressPayload | None = None
    businessDetails: OnboardingBusinessPayload | None = None
    nickname: str | None = Field(default=None, min_length=2, max_length=40)
    purposeCodes: list[str] | None = None
    tax: OnboardingTaxPayload | None = None
    tosAccepted: bool | None = None
