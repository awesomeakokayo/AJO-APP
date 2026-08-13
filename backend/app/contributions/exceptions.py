from app.core.exceptions import BadRequestException, ConflictException, NotFoundException


class ContributionNotFound(NotFoundException):
    pass


class ContributionInvalidState(BadRequestException):
    pass


class ContributionPaymentMismatch(ConflictException):
    pass


class ContributionPenaltyNotFound(NotFoundException):
    pass


class ContributionPenaltyExists(ConflictException):
    pass


class ContributionPenaltyInvalidState(BadRequestException):
    pass


class PayoutNotFound(NotFoundException):
    pass


class PayoutNotEligible(BadRequestException):
    pass


class PayoutInvalidState(BadRequestException):
    pass
